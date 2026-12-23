"""Shared pieces for scan.py and apply.py: constants, the Shortcut client, the rejection check.

Python 3.9-safe (the Mac has no newer interpreter), so annotations stay lazy.
"""

from __future__ import annotations

import json
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

API = "https://api.app.shortcut.com/api/v3"
ENV_FILE = Path.home() / ".claude" / ".env"

DEV_ID = "699c76fe-9076-4424-ba22-2bb3534f417e"
QA_ID = "6061a5e8-158e-4f42-b4a4-230dcd1fbbad"
CORE_WORKFLOW_ID = 500018252

RELEASE_FIELD = "68f8e559-4a18-4a6e-be1c-fa2f5aaa4fdb"
SKILL_SET_FIELD = "6216069e-0b41-45b7-8f1f-7d5e8b9b5983"
TECH_AREA_FIELD = "6216069e-ae53-4892-a4f2-d9cc796f1484"
PRODUCT_AREA_FIELD = "6881002d-700f-4bb7-b919-6cf8880ccdb9"
PRIORITY_FIELD = "6260361c-cc5f-475f-9758-ea5b740e5b81"

STATE_BACKLOG = 500018253
STATE_TODO = 500018254
STATE_IN_PROGRESS = 500018255
STATE_PR_REVIEW = 500018256
STATE_TESTING = 500018257
STATE_BLOCKED = 500018415
STATE_READY = 500018659
STATE_ON_HOLD = 500019399
STATE_COMPLETE = 500018258
STATE_WONT_DO = 500019415

TERMINAL_STATES = {STATE_COMPLETE, STATE_WONT_DO}
EARLY_STATES = {STATE_BACKLOG, STATE_TODO, STATE_IN_PROGRESS}

# Position in the normal flow. Blocked and On hold are side states, not "earlier", so a move
# into them never counts as a QA bounce.
FLOW_RANK = {
    STATE_BACKLOG: 0,
    STATE_TODO: 1,
    STATE_IN_PROGRESS: 2,
    STATE_PR_REVIEW: 3,
    STATE_TESTING: 4,
    STATE_READY: 5,
}

SENTINEL_RELEASE_VALUE_IDS = {
    "698b4bce-ecd7-44c3-b62a-2b49b2506c1d",  # Next release
    "698b510b-c54a-4adb-b47f-93a06852afe1",  # TBD
    "69247286-4a0c-4fcf-a3c4-85f8bf6af1ea",  # Oneday
}
# The story's custom_fields entry carries the enum value's name, so legacy placeholders (whose ids
# SKILL.md does not list) are recognised by name.
SENTINEL_RELEASE_NAMES = {"Next release", "TBD", "Oneday", "V1.0", "V1.1", "V2.0"}
CONCRETE_RELEASE_RE = re.compile(r"^(FE|Admin|API|Biller) \d+\.\d+\.\d+(\+\d+)?$")
VERSION_TAG_RE = re.compile(r"^v\d+\.\d+\.\d+(\+\d+)?$")

RETRY_STATUSES = {429, 500, 502, 503, 504}


class NotFound(Exception):
    pass


class ApiError(Exception):
    pass


def default_cache_dir() -> Path:
    # The skill's docs say C:/tmp; elsewhere the OS temp dir stands in.
    import os
    import tempfile

    return Path("C:/tmp") if os.name == "nt" else Path(tempfile.gettempdir())


def load_token(env_file: Path = ENV_FILE) -> str:
    # utf-8-sig: a PowerShell-written .env can carry a BOM that would glue itself to the first key.
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "SHORTCUT_API_TOKEN":
            return value.strip().strip('"').strip("'")
    sys.exit("SHORTCUT_API_TOKEN not found in ~/.claude/.env")


def _urllib_transport(method: str, path: str, token: str, body: Optional[dict]) -> "tuple[int, str]":
    req = urllib.request.Request(
        API + path,
        method=method,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers={"Shortcut-Token": token, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


Transport = Callable[[str, str, str, Optional[dict]], "tuple[int, str]"]


class Shortcut:
    """Thin Shortcut REST client: retries 429, 5xx and network timeouts with backoff.

    A TLS handshake timeout on the very first call killed an early hand-written scan, so every
    transport failure is retried, not only HTTP statuses.
    """

    def __init__(
        self,
        token: str,
        transport: Transport = _urllib_transport,
        sleep: Callable[[float], None] = time.sleep,
        retries: int = 5,
    ):
        self._token = token
        self._transport = transport
        self._sleep = sleep
        self._retries = retries

    def call(self, method: str, path: str, body: Optional[dict] = None) -> Any:
        last = "no attempt made"
        for attempt in range(self._retries + 1):
            try:
                status, text = self._transport(method, path, self._token, body)
            except (urllib.error.URLError, socket.timeout, ssl.SSLError, ConnectionError, TimeoutError) as e:
                last = f"{type(e).__name__}: {e}"
            else:
                if status == 404:
                    raise NotFound(path)
                if status in RETRY_STATUSES:
                    last = f"HTTP {status}"
                elif status >= 400:
                    raise ApiError(f"{method} {path} -> HTTP {status}: {text[:300]}")
                else:
                    return json.loads(text) if text else None
            if attempt < self._retries:
                self._sleep(min(2 ** attempt, 30))
        raise ApiError(f"{method} {path} failed after {self._retries + 1} attempts: {last}")

    def get(self, path: str) -> Any:
        return self.call("GET", path)

    def put(self, path: str, body: dict) -> Any:
        return self.call("PUT", path, body)


def workflow_changes(history: List[dict]) -> List[Dict[str, Any]]:
    """Flatten a /stories/{id}/history answer into chronological workflow_state_id moves."""
    moves = []
    for event in history:
        for action in event.get("actions", []):
            change = (action.get("changes") or {}).get("workflow_state_id")
            if change and "new" in change:
                moves.append(
                    {
                        "at": event.get("changed_at", ""),
                        "actor": event.get("member_id"),
                        "old": change.get("old"),
                        "new": change["new"],
                    }
                )
    moves.sort(key=lambda m: m["at"])
    return moves


def rejection(history: List[dict]) -> Optional[Dict[str, Any]]:
    """Return {'at', 'actor'} when QA (or anyone but the dev) bounced the ticket backward.

    REJECTED = the latest move out of Testing / Ready for deploy into an earlier flow state was
    not made by the dev, and QA did not move it into Testing / Ready for deploy again afterwards.
    A bounce the dev made himself (pulling his own ticket back) is not a rejection.
    """
    moves = workflow_changes(history)
    bounce_idx = None
    for i, m in enumerate(moves):
        old_rank = FLOW_RANK.get(m["old"])
        new_rank = FLOW_RANK.get(m["new"])
        if m["old"] in (STATE_TESTING, STATE_READY) and new_rank is not None and old_rank is not None:
            if new_rank < old_rank and m["actor"] != DEV_ID:
                bounce_idx = i
    if bounce_idx is None:
        return None
    for m in moves[bounce_idx + 1 :]:
        if m["actor"] == QA_ID and m["new"] in (STATE_TESTING, STATE_READY):
            return None
    bounce = moves[bounce_idx]
    return {"at": bounce["at"], "actor": bounce["actor"]}


def release_value(story: dict) -> Optional[str]:
    """The story's Release value_id, or None when unset."""
    for cf in story.get("custom_fields", []):
        if cf.get("field_id") == RELEASE_FIELD:
            return cf.get("value_id")
    return None


def merge_custom_fields(existing: List[dict], changes: List[dict]) -> "tuple[List[dict], List[dict]]":
    """Merge `changes` into the story's FULL custom_fields array; return (merged, applied).

    PUT replaces the whole array, so every existing entry is kept. Insert-only: a field that
    already holds a value is never overwritten, except a sentinel Release (Next release / TBD /
    Oneday), which counts as unset.
    """
    merged = [{k: cf[k] for k in ("field_id", "value_id", "value") if k in cf} for cf in existing]
    by_field = {cf["field_id"]: i for i, cf in enumerate(merged)}
    applied = []
    for change in changes:
        field_id, value_id = change["field_id"], change["value_id"]
        idx = by_field.get(field_id)
        if idx is not None:
            current = merged[idx].get("value_id")
            settable = field_id == RELEASE_FIELD and (
                current in SENTINEL_RELEASE_VALUE_IDS or merged[idx].get("value") in SENTINEL_RELEASE_NAMES
            )
            if current is not None and not settable:
                continue
            merged[idx] = {"field_id": field_id, "value_id": value_id}
        else:
            merged.append({"field_id": field_id, "value_id": value_id})
            by_field[field_id] = len(merged) - 1
        applied.append(change)
    return merged, applied
