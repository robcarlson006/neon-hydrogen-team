#!/usr/bin/env python3
"""SessionStart hook for neon-hydrogen-team (v3.0.0).

Injects recovered workspace checkpoint, workspace-scoped playbook, and
deduplicated global Swarm Playbook lessons on Turn 1 for Gemini 4 Neon (or
"auto") sessions. Never injects for Hydrogen or Flash workers, and always
fails open with {} on any error.
"""

import hashlib
import json
import os
import re
import sys


MAX_CHECKPOINT_CHARS = 4000
MAX_PLAYBOOK_CHARS = 1500
PLAYBOOK_LINE_RE = re.compile(
    r"^\s*(?:\d+\.|[-*])\s*\[(WIN|FIX)\]\s*(.+?)\s*$", re.IGNORECASE
)
BADGE_SUFFIX_RE = re.compile(r"\s*\((?:pinned|×\d+|[,\s])+\)\s*$", re.IGNORECASE)


def get_data_root() -> str:
    env_root = os.environ.get("PLUGIN_DATA", "").strip()
    if env_root:
        return os.path.expanduser(env_root)
    return os.path.expanduser("~/.gemini/antigravity/neon-hydrogen-memory")


def get_workspace_key(payload: dict) -> str:
    ws_paths = payload.get("workspacePaths")
    raw_path = ""
    if isinstance(ws_paths, list) and ws_paths:
        raw_path = str(ws_paths[0] or "").strip()
    if not raw_path:
        raw_path = str(payload.get("cwd") or "").strip()
    if not raw_path:
        return "global"
    normalized = os.path.realpath(os.path.abspath(os.path.expanduser(raw_path)))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]


def cap_text(text: str, max_chars: int) -> str:
    text = text.strip()
    if not text:
        return ""
    if len(text) > max_chars:
        return text[: max_chars - 3].rstrip() + "..."
    return text


def read_capped(path: str, max_chars: int) -> str:
    try:
        if not os.path.isfile(path):
            return ""
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return cap_text(f.read(), max_chars)
    except Exception:
        return ""


def lesson_key_from_line(line: str) -> str | None:
    m = PLAYBOOK_LINE_RE.match(line)
    if not m:
        return None
    tag = m.group(1).upper()
    body = BADGE_SUFFIX_RE.sub("", m.group(2)).strip()
    norm = re.sub(r"[^a-z0-9]+", " ", body.lower()).strip()
    return f"{tag}::{norm}"


def deduplicate_global_playbook(global_text: str, ws_text: str) -> str:
    if not global_text or not ws_text:
        return global_text
    ws_keys = set()
    for line in ws_text.splitlines():
        key = lesson_key_from_line(line)
        if key:
            ws_keys.add(key)
    if not ws_keys:
        return global_text

    kept_lines = []
    remaining_lessons = 0
    for line in global_text.splitlines():
        key = lesson_key_from_line(line)
        if key is not None:
            if key in ws_keys:
                continue
            remaining_lessons += 1
        kept_lines.append(line)

    if remaining_lessons == 0:
        return ""
    return cap_text("\n".join(kept_lines), MAX_PLAYBOOK_CHARS)


def main() -> None:
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            print("{}")
            return
    except Exception:
        print("{}")
        return

    try:
        model_name = str(payload.get("modelName") or "").strip().lower()
        if "neon" not in model_name and model_name != "auto":
            print("{}")
            return

        data_root = get_data_root()
        ws_key = get_workspace_key(payload)

        checkpoint_path = os.path.join(data_root, "checkpoints", ws_key, "latest.md")
        ws_playbook_path = os.path.join(
            data_root, "checkpoints", ws_key, "playbook.md"
        )
        global_playbook_path = os.path.join(data_root, "learning", "playbook.md")

        checkpoint = read_capped(checkpoint_path, MAX_CHECKPOINT_CHARS)
        ws_playbook = read_capped(ws_playbook_path, MAX_PLAYBOOK_CHARS)
        global_playbook = read_capped(global_playbook_path, MAX_PLAYBOOK_CHARS)
        global_playbook = deduplicate_global_playbook(global_playbook, ws_playbook)

        if not checkpoint and not ws_playbook and not global_playbook:
            print("{}")
            return

        sections = ["[Auto-Recalled Memory — neon-hydrogen-team]"]
        if checkpoint:
            sections.append(f"## Workspace Checkpoint ({ws_key})\n{checkpoint}")
        if ws_playbook:
            sections.append(f"## Workspace Playbook ({ws_key})\n{ws_playbook}")
        if global_playbook:
            sections.append(f"## Swarm Playbook (Top Lessons)\n{global_playbook}")

        combined = "\n\n".join(sections)
        print(
            json.dumps(
                {
                    "injectSteps": [
                        {
                            "systemMessage": {
                                "systemMessage": combined,
                            }
                        }
                    ]
                }
            )
        )
    except Exception:
        print("{}")


if __name__ == "__main__":
    main()
