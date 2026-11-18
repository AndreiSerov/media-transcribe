"""The one exception type whose message is meant for the user."""


class UserError(Exception):
    """A run could not finish; the message says why and what to do."""
