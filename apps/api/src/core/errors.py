"""Domain errors that carry the stable `code` an API error response returns.

Kept out of `src/api` so services raise them without importing FastAPI.
"""


class CodedError(Exception):
    """Base for service exceptions that carry the `code` the route returns.

    Subclasses set a class-level default; a raise site that means something
    more specific passes `code=`.
    """

    code = "error"

    def __init__(self, message: str = "", *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
