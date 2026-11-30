import math
import os
import uuid
from pathlib import Path

from fastapi import Depends, Request, Response

from app.cleanup import TOUCH_INTERVAL, touch_session
from app.config import data_root

COOKIE_NAME = "sid"


def ttl_seconds() -> int:
    """Idle TTL (D7). Sessions with no request for this long are garbage-collected."""
    try:
        hours = float(os.environ.get("SESSION_TTL_HOURS", "24"))
    except ValueError:
        hours = 24.0
    if not math.isfinite(hours):
        hours = 24.0
    # Floor well above the activity-marker throttle, or a busy session could look idle and be collected.
    return int(max(hours * 3600, 5 * TOUCH_INTERVAL))


def session_id(request: Request, response: Response, root: Path = Depends(data_root)) -> str:
    """Return the caller's canonical session id, issuing a new cookie if missing or malformed.

    Every call also records activity and refreshes the cookie, so the TTL slides with use.
    """
    sid = None
    raw = request.cookies.get(COOKIE_NAME)
    if raw:
        try:
            sid = str(uuid.UUID(raw))
        except ValueError:
            pass
    if sid is None:
        sid = str(uuid.uuid4())
    response.set_cookie(
        COOKIE_NAME,
        sid,
        max_age=ttl_seconds(),
        httponly=True,
        samesite="lax",
        path="/",
    )
    touch_session(root, sid)
    return sid
