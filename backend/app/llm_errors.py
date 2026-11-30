class LLMError(Exception):
    """A user-facing provider failure. `message` never contains the API key."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
