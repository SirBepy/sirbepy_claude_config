"""Skill scripts reach Joe's API tokens through the Conductor token broker, never a token file.

Root CLAUDE.md's "never read a token file" rule covers scripts too (Joe, 2026-12-26, pc-1417:
"Route the scripts through cc_api.py"). This module loads the Conductor repo's own
`scripts/cc-api/cc_api.py` and forwards one service, method, path and body; the token stays in the
broker. It works only inside a Conductor chat, where CC_BROKER_TOKEN and CC_BROKER_URL are set.

Python 3.9-safe (the Mac has no newer interpreter).
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from typing import Any, Optional, Tuple

# The Windows checkout. CC_API_PY names the script where the Conductor repo lives elsewhere (the Mac).
DEFAULT_CC_API = Path.home() / "Desktop" / "Projects" / "claude_conductor" / "scripts" / "cc-api" / "cc_api.py"


class BrokerError(Exception):
    """The broker refused the call or could not be reached; repeating the same call will not help."""


_cc_api_module = None


def cc_api_path() -> Path:
    return Path(os.environ.get("CC_API_PY") or DEFAULT_CC_API)


def _cc_api():
    global _cc_api_module
    if _cc_api_module is None:
        path = cc_api_path()
        if not path.is_file():
            raise BrokerError(f"cc_api.py not found at {path}; set CC_API_PY to the Conductor repo's scripts/cc-api/cc_api.py")
        spec = importlib.util.spec_from_file_location("cc_api", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _cc_api_module = module
    return _cc_api_module


def request(service: str, method: str, path: str, body: Optional[Any] = None) -> Tuple[int, str]:
    """(status, text) of one call through the broker.

    An upstream HTTP error comes back as its status and the broker's error text, so the caller's own
    404 and retry rules still apply. A broker refusal (no Conductor session, unbound service, a write
    its policy denies, unreachable) has no upstream status and raises BrokerError.
    """
    answer = _cc_api().call(service, path, method, body)
    if answer.get("ok"):
        if answer.get("truncated"):
            raise BrokerError(f"{method} {path}: the broker cut the answer at its size cap")
        return int(answer.get("status") or 200), answer.get("body") or ""
    if isinstance(answer.get("status"), int):
        return answer["status"], answer.get("error") or ""
    code = f" [{answer['code']}]" if answer.get("code") else ""
    raise BrokerError(f"{method} {path}: broker refused{code}: {answer.get('error') or 'no reason given'}")
