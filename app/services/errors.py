class CommerceError(Exception):
    """Stable, transport-independent business error."""
    def __init__(self, code: str, message: str, status_code: int = 409, **details):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, **self.details}
