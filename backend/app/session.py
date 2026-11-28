import uuid

from fastapi import Request, Response

COOKIE_NAME = "sid"
COOKIE_MAX_AGE = 24 * 60 * 60  # D7: ephemeral sandbox, TTL cleanup lands in ticket 10


def session_id(request: Request, response: Response) -> str:
    """Return the caller's canonical session id, issuing a new cookie if missing or malformed."""
    raw = request.cookies.get(COOKIE_NAME)
    if raw:
        try:
            return str(uuid.UUID(raw))
        except ValueError:
            pass
    sid = str(uuid.uuid4())
    response.set_cookie(
        COOKIE_NAME,
        sid,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return sid
