#!/usr/bin/env python3
"""PreToolUse guard for neon-hydrogen-team.

Blocks Gemini 4 Neon from directly calling edit_file or write_file on
workspace source files so all coding is delegated to Hydrogen via swarm.

Allows:
- Any non-Neon model (Hydrogen, Gemini 3.8 Flash, etc.)
- Writes inside artifactDirectoryPath or /tmp/ (plans, walkthroughs, scratch)
- Explicit user override phrase ("override: code directly")
"""

import json
import os
import sys


OVERRIDE_PHRASES = (
    "override: code directly",
    "override: neon code",
    "code it yourself",
)


def is_subpath(target: str, parent: str) -> bool:
    if not target or not parent:
        return False
    try:
        t = os.path.realpath(os.path.abspath(target))
        p = os.path.realpath(os.path.abspath(parent))
        return os.path.commonpath([t, p]) == p
    except ValueError:
        return False


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        # Fail open on malformed stdin so we never brick tool execution.
        print(json.dumps({"decision": "allow"}))
        return

    model_name = str(payload.get("modelName") or "").lower()
    # Only enforce when the active model is Neon.
    if "neon" not in model_name:
        print(json.dumps({"decision": "allow"}))
        return

    last_user_input = str(payload.get("lastUserInput") or "").lower()
    if any(phrase in last_user_input for phrase in OVERRIDE_PHRASES):
        print(json.dumps({"decision": "allow"}))
        return

    tool_call = payload.get("toolCall") or {}
    args = tool_call.get("args") or {}
    target_path = str(args.get("Path") or args.get("path") or "")
    artifact_dir = str(payload.get("artifactDirectoryPath") or "")

    # Always allow Neon to write plans, walkthroughs, and scratch files.
    if is_subpath(target_path, artifact_dir) or is_subpath(target_path, "/tmp"):
        print(json.dumps({"decision": "allow"}))
        return

    print(
        json.dumps(
            {
                "decision": "deny",
                "reason": (
                    "Neon is in Architect-Only mode (neon-hydrogen-team plugin). "
                    "Do not edit workspace files directly. Load the "
                    "`neon-hydrogen-delegate` skill and delegate this code edit "
                    "to the Hydrogen (`coder`) worker via `swarm`. "
                    "(User can bypass with 'override: code directly'.)"
                ),
            }
        )
    )


if __name__ == "__main__":
    main()
