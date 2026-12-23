from mongoengine import DateTimeField, DynamicDocument, IntField, StringField


class LoginAttemptModel(DynamicDocument):
    """Failed logins in a row, per account name and per address (login guard)."""
    key = StringField(primary_key=True)   # "user:<sha256>" or "ip:<address>"
    failures = IntField(default=0)
    last = DateTimeField()                # the latest failure
    locked_until = DateTimeField()

    meta = {
        'collection': 'login_attempts',
        # forgotten a day after the last failure
        'indexes': [{'fields': ['last'], 'expireAfterSeconds': 86400}],
    }


__all__ = ["LoginAttemptModel"]
