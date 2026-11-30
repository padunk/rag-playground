"""Idle-TTL garbage collection of anonymous sessions (D7).

A session's activity marker is `<root>/sessions/<sid>/.last_seen` (its mtime). The sweep removes a
session's whole sandbox directory and its Chroma collection once the marker is older than the TTL.
It is idempotent and only touches the expired session: the directory is first renamed away
atomically (so a request arriving mid-sweep starts a fresh, empty session instead of racing a
half-deleted one), then its collection and files are deleted.
"""

import asyncio
import contextlib
import logging
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

MARKER = ".last_seen"
TOUCH_INTERVAL = 60.0  # don't hit the disk on every request
TRASH_PREFIX = ".deleting-"
_COLLECTION_RE = re.compile(r"^s_[0-9a-f]{32}$")


def _sessions_dir(root: Path) -> Path:
    return root / "sessions"


def touch_session(root: Path, sid: str, now: float | None = None) -> None:
    """Record activity for `sid` (throttled). Never raises: bookkeeping must not fail a request."""
    now = time.time() if now is None else now
    try:
        d = _sessions_dir(root) / str(uuid.UUID(sid))
        marker = d / MARKER
        try:
            if now - marker.stat().st_mtime < TOUCH_INTERVAL:
                return
        except FileNotFoundError:
            d.mkdir(parents=True, exist_ok=True)
        marker.touch()
        os.utime(marker, (now, now))
    except Exception:
        logger.exception("Failed to record session activity")


def _last_activity(d: Path) -> float:
    """Marker mtime; sessions without one (pre-TTL data, crashes) fall back to the newest mtime inside."""
    try:
        return (d / MARKER).stat().st_mtime
    except FileNotFoundError:
        pass
    newest = d.stat().st_mtime
    for p in d.rglob("*"):
        with contextlib.suppress(OSError):
            newest = max(newest, p.stat().st_mtime)
    return newest


@dataclass
class SweepResult:
    sessions: list[str] = field(default_factory=list)  # expired sessions removed
    orphan_collections: list[str] = field(default_factory=list)


def _is_uuid(name: str) -> bool:
    try:
        return str(uuid.UUID(name)) == name
    except ValueError:
        return False


def sweep(root: Path, ttl: float, now: float | None = None) -> SweepResult:
    """Delete sessions idle for longer than `ttl` seconds, plus Chroma collections with no session."""
    # local: avoid importing chromadb for plain session handling (session.py imports this module)
    from chromadb.errors import NotFoundError

    from app.index import get_store

    now = time.time() if now is None else now
    result = SweepResult()
    sessions = _sessions_dir(root)
    store = get_store(root)

    # A missing sessions dir still has to fall through to the orphan-collection sweep below.
    for entry in sorted(sessions.iterdir()) if sessions.exists() else []:
        try:
            if entry.name.startswith(TRASH_PREFIX):  # leftover from a crashed sweep
                shutil.rmtree(entry, ignore_errors=True)
                continue
            if not entry.is_dir() or not _is_uuid(entry.name):
                continue
            if now - _last_activity(entry) <= ttl:
                continue
            trash = sessions / f"{TRASH_PREFIX}{uuid.uuid4().hex}"
            try:
                entry.rename(trash)  # atomic: from here on the session is gone for new requests
            except OSError:
                continue
            if now - _last_activity(trash) <= ttl:
                # A request touched the session between the expiry check and the rename: give it back.
                with contextlib.suppress(OSError):
                    trash.rename(entry)
                    continue
            with store.lock, contextlib.suppress(NotFoundError):
                store.client.delete_collection(f"s_{uuid.UUID(entry.name).hex}")
            shutil.rmtree(trash, ignore_errors=True)
            result.sessions.append(entry.name)
        except Exception:
            logger.exception("Failed to collect session %s", entry.name)

    # Collections whose session directory no longer exists (crash between steps, manual deletion).
    try:
        with store.lock:
            for col in store.client.list_collections():
                name = col.name
                if _COLLECTION_RE.match(name) and not (sessions / str(uuid.UUID(name[2:]))).exists():
                    store.client.delete_collection(name)
                    result.orphan_collections.append(name)
    except Exception:
        logger.exception("Failed to sweep orphan collections")
    return result


async def sweep_forever(root: Path, ttl: float, interval: float) -> None:
    """Sweep now, then every `interval` seconds, off the event loop. A failed sweep never stops the loop."""
    while True:
        try:
            result = await asyncio.to_thread(sweep, root, ttl)
            if result.sessions or result.orphan_collections:
                logger.info(
                    "Session GC removed %d session(s), %d orphan collection(s)",
                    len(result.sessions),
                    len(result.orphan_collections),
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Session GC sweep failed")
        await asyncio.sleep(interval)
