from mongoengine import DateTimeField, DynamicDocument, IntField, StringField


class LoginAttemptModel(DynamicDocument):
    """Failed logins of an address: at one account name, and in all (login guard)."""
    key = StringField(primary_key=True)   # "pair:<sha256 of the name>:<address>" or "ip:<address>"
    failures = IntField(default=0)
    first = DateTimeField()               # the first failure counted
    last = DateTimeField()                # the latest failure
    locked_until = DateTimeField()

    meta = {
        'collection': 'login_attempts',
        # forgotten a day after the last failure
        'indexes': [{'fields': ['last'], 'expireAfterSeconds': 86400}],
    }


__all__ = ["LoginAttemptModel"]
