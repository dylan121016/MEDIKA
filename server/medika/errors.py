"""Errors with the standard API shape ``{"error": {"code": "...", "message": "plain words"}}``.

Raise these anywhere (vault, brain, runtime, importers); ``app.py`` turns them into responses.
``message`` is shown to the user, so write it in plain, kind words.
"""

from __future__ import annotations


class MEDIKAError(Exception):
    status: int = 400
    code: str = "bad_request"

    def __init__(self, message: str, *, code: str | None = None, status: int | None = None):
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status is not None:
            self.status = status

    def body(self) -> dict:
        return error_body(self.code, self.message)


class BadRequest(MEDIKAError):
    status, code = 400, "bad_request"


class NotFound(MEDIKAError):
    status, code = 404, "not_found"


class Forbidden(MEDIKAError):
    status, code = 403, "forbidden"


class MemberLocked(MEDIKAError):
    """A profile with a passcode that is not unlocked in this launch (L5)."""

    status, code = 423, "locked"


class Conflict(MEDIKAError):
    status, code = 409, "conflict"


class ModelUnavailable(MEDIKAError):
    """No usable model for the role (not downloaded, failed to load, out of memory)."""

    status, code = 503, "model_unavailable"


class NotImplementedYet(MEDIKAError):
    status, code = 501, "not_implemented"

    def __init__(self, what: str):
        super().__init__(f"{what} is not built yet.")


def error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}
