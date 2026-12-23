"""Slows down password guessing: after LOGIN_MAX_FAILURES wrong passwords in
a row for one account name, or from one address, logging in is refused for
LOGIN_LOCK_MINUTES. A successful login starts the count again.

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


def enabled():
    return Config.LOGIN_MAX_FAILURES > 0 and Config.LOGIN_LOCK_MINUTES > 0


def _keys(username, ip):
    keys = []
    name = (username or '').strip().lower()
    if name:
        keys.append('user:' + hashlib.sha256(name.encode('utf-8', 'replace')).hexdigest())
    if ip:
        keys.append('ip:' + str(ip)[:64])
    return keys


def client_ip(request):
    """The address the request came from. Behind the reverse proxy this is
    what the proxy reports (ProxyFix reads the header's last entry, the one
    the proxy itself wrote: a client cannot choose it)."""
    return request.remote_addr or ''


def locked_seconds(username, ip):
    """Seconds until a login may be tried again (0: not locked)."""
    if not enabled():
        return 0
    now, left = _now(), 0
    for row in LoginAttemptModel.objects(key__in=_keys(username, ip)):
        if row.locked_until and row.locked_until > now:
            left = max(left, int(math.ceil((row.locked_until - now).total_seconds())))
    return left


def record_failure(username, ip):
    """Count a wrong password; returns the seconds locked for (0: not yet)."""
    if not enabled():
        return 0
    now, left = _now(), 0
    for key in _keys(username, ip):
        # failures long ago are not "in a row" with this one
        LoginAttemptModel.objects(key=key, last__lt=now - _window()).delete()
        row = LoginAttemptModel.objects(key=key).modify(
            upsert=True, new=True, inc__failures=1, set__last=now)
        if row.failures >= Config.LOGIN_MAX_FAILURES:
            until = now + _window()
            LoginAttemptModel.objects(key=key).update(set__locked_until=until, set__failures=0)
            left = max(left, int(_window().total_seconds()))
    return left


def record_success(username, ip):
    if enabled():
        LoginAttemptModel.objects(key__in=_keys(username, ip)).delete()


def waste_time(password):
    """For an account that does not exist: as slow as checking a real one."""
    check_password(_DUMMY_HASH, password or '')


def locked_response(seconds):
    minutes = max(1, int(math.ceil(seconds / 60)))
    body = {'success': False, 'code': 'locked', 'retry_after': int(seconds),
            'message': f'Too many failed login attempts. Try again in {minutes} minute(s).'}
    return body, 429, {'Retry-After': str(int(seconds))}
