"""PreToolUse hook: block driving a zng app or its e2e suite against the DEV backend.

Two real incidents on 2026-08-25, the second after the first was already
apologised for in Slack, which is why this is a hook and not a rule.

Morning: the zng-app e2e suite was pointed at dev. Its fixture bootstrap
registers its own users, generating a phone as `415` + 7 random digits, which
routinely lands on an impossible NANP exchange (`415-100-...`, `415-147-...`).
Dev's notification service handed each to real Twilio, producing `21211
Invalid 'To' Phone Number` ERRORs in CloudWatch `/ecs/notification`. Its
negative tests also log expected 403s to `/ecs/core`. A teammate asked for it
to stop and the dev agreed to keep that testing local.

Evening: two builder dispatches were told to run
`flutter run ... --dart-define-from-file=.env.dev` so OTP and card linking
would be "real". Three more Twilio ERRORs in 15 minutes, Amazon Q fired an
`@here`, and the team started hunting an incident hours after being told it
had stopped.

The generated-number technique is safe LOCALLY and only locally: local's
Twilio sender is fake so no SMS can leave the machine, and the phone-lookup
gate is a local postgres row. `.env.dev` has neither property. Local also has
an OTP bypass (`000000`) and a debit-card cheat endpoint that skips Fiserv, so
almost nothing genuinely requires dev.

Scope (deliberately narrow, same reasoning as flutter-workdir-guard): HARD
BLOCK only when a command DRIVES something against dev - a flutter/dart
run/build/drive/test carrying a dev env file or dev host, or the e2e runner
with a dev target. Everything else that merely mentions a dev host (curl
probes, grepping the env file, reading config) only WARNS, because a blanket
block would get this hook switched off and then it protects nothing.

Override: set CLAUDE_DEV_BACKEND_BYPASS=1 in this session's environment
(settings.json "env", or exported before launching claude) when hitting dev
is genuinely the task (verifying an already-deployed fix) - an inline prefix
on the command itself does not reach this hook. If you do, use a real
reachable phone number, never a generated one, and run no negative tests.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

_HOOKS_DIR = Path(__file__).resolve().parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

try:
    import _hookboot  # retries a shared module another session is mid-way through writing
    from _hooklib import read_payload, deny, tokenize_segment as tokenize, basename, split_gate_segments_deep
except Exception as e:
    sys.stderr.write(
        f"[dev-backend-guard] FATAL: cannot import _hooklib ({e}); blocking to avoid silently disabling this guard.\n"
    )
    sys.exit(2)

OVERRIDE_ENV = "CLAUDE_DEV_BACKEND_BYPASS"
# Must be set in this session's environment (settings.json "env", or exported
# before launching claude); an inline `VAR=1 <cmd>` prefix never reaches this
# hook, since PreToolUse reads the command string before any shell parses it.

APP_RUNNERS = {"flutter", "flutter.bat", "flutter.exe", "dart", "dart.exe", "dart.bat", "fvm", "fvm.exe"}
DRIVING_SUBCOMMANDS = {"run", "build", "drive", "test"}

E2E_RUNNERS = {"node", "node.exe", "npm", "npm.cmd", "pnpm", "pnpm.cmd", "yarn", "yarn.cmd"}

# Commands that only set env vars and then exec the rest of the line.
ENV_WRAPPERS = {"cross-env", "cross-env.cmd", "cross-env-shell", "cross-env-shell.cmd", "env"}
# The wrappers' own flags that take a separate value (`env -u VAR`, `env -C DIR`).
ENV_WRAPPER_VALUE_FLAGS = {"-u", "--unset", "-C", "--chdir", "-S", "--split-string"}

# Anything pointing a build or a suite at the deployed dev environment.
DEV_MARKERS = (
    ".env.dev",
    "api.dev.ng.zirtue.com",
    "dev.pay.zirtue.com",
    "dev.ng.zirtue.com",
)

# `--target` is also a flag on tsc, cargo, docker and vite, so a nonlocal target
# alone cannot block - the segment must also name an e2e entrypoint. Otherwise
# `npm run build --target=production` reads as an e2e run against "production".
E2E_ENTRYPOINT_RE = re.compile(r"run-all|e2e", re.IGNORECASE)

# `--target=dev`, `--target dev`, `E2E_TARGET=dev`, `$env:E2E_TARGET = "dev"`.
E2E_TARGET_RE = re.compile(
    r"""(?:--?target[=\s]+|E2E_TARGET\s*=\s*)['"]?(?P<value>[A-Za-z0-9_-]+)""",
    re.IGNORECASE,
)

# A leading `VAR=value` env assignment (e.g. `E2E_TARGET=dev node run-all.js`)
# is not the executable; skip it when looking for the real command name.
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def allow(message: str = "") -> None:
    if message:
        print(message)
    sys.exit(0)


def dev_marker_in(text: str) -> str | None:
    """Substring match, but the char right after the marker can't be
    alnum - so '.env.dev' matches '.env.dev.json' but not '.env.device'.
    """
    low = text.lower()
    for marker in DEV_MARKERS:
        idx = low.find(marker)
        while idx != -1:
            end = idx + len(marker)
            if end >= len(low) or not low[end].isalnum():
                return marker
            idx = low.find(marker, idx + 1)
    return None


def executable_token(tokens: list[str]) -> str | None:
    """First token that isn't a leading env assignment or an env-setting
    wrapper, i.e. the real command name. `--types node` on a tsc invocation
    has "node" as a basename too, but it is an argument value, not the
    executable - using any-token membership in E2E_RUNNERS blocked a plain
    tsc compile whose file list happened to contain an "e2e" path segment
    (todo 1066). Skipping the wrapper keeps `cross-env E2E_TARGET=dev node
    run-all.js` reading as node, which only checking the first token let
    through.
    """
    after_wrapper = False
    skip_value = False
    for tok in tokens:
        if skip_value:
            skip_value = False
            continue
        if ENV_ASSIGN_RE.match(tok) or basename(tok) in ENV_WRAPPERS:
            after_wrapper = after_wrapper or basename(tok) in ENV_WRAPPERS
            continue
        if after_wrapper and tok.startswith("-"):
            skip_value = tok in ENV_WRAPPER_VALUE_FLAGS
            continue
        return tok
    return None


def nonlocal_e2e_target(segment: str) -> str | None:
    """Return the target value when an e2e target is set to anything but local."""
    for match in E2E_TARGET_RE.finditer(segment):
        value = match.group("value").lower()
        if value and value not in {"local", "localhost"}:
            return value
    return None


def block(reason: str) -> None:
    deny(
        f"[dev-backend-guard] Blocked: {reason} On 2026-08-25 this put invalid-phone Twilio ERRORs "
        "into CloudWatch twice in one day, the second time hours after the team was told it had "
        "stopped, and set off an @here incident hunt. Generated test numbers reach real Twilio on "
        "dev but cannot on local, and negative tests log expected 403s that page people. Use local: "
        "it has the '000000' OTP bypass and a debit-card cheat endpoint that skips Fiserv, which "
        "covers essentially every verification task. If hitting dev is genuinely the point, set "
        f"{OVERRIDE_ENV}=1 in this session's environment (settings.json \"env\", or exported "
        "before launching claude) - an inline prefix on the command itself does not reach this "
        "hook. Use a real reachable phone number, and run no negative tests."
    )


def main() -> None:
    payload = read_payload()
    command = (payload.get("tool_input") or {}).get("command", "") or ""
    if not command.strip():
        allow()
    if os.environ.get(OVERRIDE_ENV):
        allow()

    # Deep: the app run inside `bash -c "echo hi; fvm flutter run ..."` is one quoted token otherwise.
    for segment in split_gate_segments_deep(command):
        tokens = tokenize(segment)
        if not tokens:
            continue
        lowered = [t.lower() for t in tokens]
        basenames = {basename(t) for t in tokens}
        exe = executable_token(tokens)
        exe_basename = basename(exe) if exe is not None else ""

        target = nonlocal_e2e_target(segment)
        if (
            target is not None
            and E2E_ENTRYPOINT_RE.search(segment)
            and (exe_basename in E2E_RUNNERS or "run-all" in segment.lower())
        ):
            block(f"this runs the e2e suite against the '{target}' target.")

        seg_marker = dev_marker_in(segment)
        if seg_marker is None:
            continue

        if basenames & APP_RUNNERS and any(t in DRIVING_SUBCOMMANDS for t in lowered):
            block(f"this drives the app against the DEV backend ('{seg_marker}').")

        if exe_basename in E2E_RUNNERS:
            block(f"this runs a Node script against the DEV backend ('{seg_marker}').")

    marker = dev_marker_in(command)
    if marker:
        allow(
            f"[dev-backend-guard] Warning: this command references the dev environment ('{marker}'). "
            "Not blocked, since it does not drive the app or the suite. Anything that registers a "
            "user, sends an OTP, or links a card on dev shows up in the team's CloudWatch alerts."
        )
    allow()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.stderr.write(f"[dev-backend-guard] hook error, failing open: {e}\n")
        sys.exit(0)
