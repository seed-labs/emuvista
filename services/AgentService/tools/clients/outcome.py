"""Structured failures returned by service operations."""


class ToolOutcomeError(RuntimeError):
    """A service operation could not confirm success and can explain the next step."""

    def __init__(self, outcome, reason, *, retryable, **details):
        super().__init__(reason)
        self.result = {'outcome': outcome, 'reason': reason, 'retryable': retryable, **details}
