"""The one exception type whose message is meant for the user."""


class UserError(Exception):
    """A run could not finish; the message says why and what to do."""

    # Names a kind of error to the MCP server, which adds words for an agent to the message.
    marker: str | None = None
