"""Slows down password guessing without letting people lock each other out.

Two counts, both for LOGIN_LOCK_MINUTES:

- one address at one account name: LOGIN_MAX_FAILURES wrong passwords in a
  row stop *that address* from logging in to *that account*. The same
  account from anywhere else is not affected, so nobody can shut another
  person out by typing their name with wrong passwords; a successful login
  starts this count again.
- one address, whatever the names: LOGIN_MAX_FAILURES_IP wrong passwords
  within LOGIN_LOCK_MINUTES stop the address altogether. It is higher,
  because many people can share an address, and a successful login does
  not clear it (or one valid account would let the guessing go on).

Account names are counted whether or not the account exists, so a lock says
nothing about which accounts there are.
"""
import datetime
import hashlib
import math

from config import Config
from database import LoginAttemptModel
from .passwords import check_password, hash_password

# checked when the account does not exist, so that answer takes as long as a wrong password
_DUMMY_HASH = hash_password("no such account")


def _now():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def _window():
    return datetime.timedelta(minutes=max(Config.LOGIN_LOCK_MINUTES, 0))


def _pair_key(username, ip):
    """This address at this account name (None: no name or no address)."""
    name = (username or '').strip().lower()
    if not name or not ip:
        return None
    return 'pair:' + hashlib.sha256(name.encode('utf-8', 'replace')).hexdigest() + ':' + str(ip)[:64]


def _ip_key(ip):
    return 'ip:' + str(ip)[:64] if ip else None


def _limits(username, ip):
    """[(key, failures allowed, scope, counted in a row)] for the counts in use."""
    out = []
    if Config.LOGIN_LOCK_MINUTES <= 0:
        return out
    pair, address = _pair_key(username, ip), _ip_key(ip)
    if pair and Config.LOGIN_MAX_FAILURES > 0:
        out.append((pair, Config.LOGIN_MAX_FAILURES, 'account', True))
    if address and Config.LOGIN_MAX_FAILURES_IP > 0:
        out.append((address, Config.LOGIN_MAX_FAILURES_IP, 'ip', False))
    return out


def client_ip(request):
    """The address the request came from. Behind reverse proxies this is
    what they report (ProxyFix, TRUSTED_PROXY_HOPS entries from the end of
    the header: a client cannot choose it)."""
    return request.remote_addr or ''


def locked(username, ip):
    """(seconds until a login may be tried again, 'account' | 'ip'); (0, None) when not locked."""
    limits = _limits(username, ip)
    now, left, scope = _now(), 0, None
    scopes = {key: s for key, _, s, _ in limits}
    for row in LoginAttemptModel.objects(key__in=list(scopes)):
        if row.locked_until and row.locked_until > now:
            seconds = int(math.ceil((row.locked_until - now).total_seconds()))
            if seconds > left:
                left, scope = seconds, scopes[row.key]
    return left, scope


def locked_seconds(username, ip):
    return locked(username, ip)[0]


def record_failure(username, ip):
    """Count a wrong password; returns (seconds locked for, scope), (0, None) when not locked by it."""
    now, left, scope = _now(), 0, None
    for key, allowed, kind, in_a_row in _limits(username, ip):
        if in_a_row:
            # failures long ago are not "in a row" with this one
            LoginAttemptModel.objects(key=key, last__lt=now - _window()).delete()
        else:
            # a fixed period from the first failure, then the count starts again
            LoginAttemptModel.objects(key=key, first__lt=now - _window()).delete()
        row = LoginAttemptModel.objects(key=key).modify(
            upsert=True, new=True, inc__failures=1, set__last=now, set_on_insert__first=now)
        if row.failures >= allowed:
            LoginAttemptModel.objects(key=key).update(
                set__locked_until=now + _window(), set__failures=0, set__first=now)
            seconds = int(_window().total_seconds())
            if seconds > left:
                left, scope = seconds, kind
    return left, scope


def record_success(username, ip):
    """Logged in: this address starts again at this account. (The count for
    the address as a whole only runs out with time.)"""
    key = _pair_key(username, ip)
    if key:
        LoginAttemptModel.objects(key=key).delete()


def waste_time(password):
    """For an account that does not exist: as slow as checking a real one."""
    check_password(_DUMMY_HASH, password or '')


def locked_response(seconds, scope=None):
    minutes = max(1, int(math.ceil(seconds / 60)))
    body = {'success': False, 'code': 'locked', 'scope': scope or 'account', 'retry_after': int(seconds),
            'message': f'Too many failed login attempts. Try again in {minutes} minute(s).'}
    return body, 429, {'Retry-After': str(int(seconds))}
