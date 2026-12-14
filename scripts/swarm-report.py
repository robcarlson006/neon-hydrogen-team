#!/usr/bin/env python3
"""Zero-dependency telemetry & health report CLI for neon-hydrogen-team (v3.1.0)."""

import argparse
import json
import os
import re
import sys


PLAYBOOK_LINE_RE = re.compile(
    r"^\s*(?:\d+\.|[-*])\s*\[(WIN|FIX)\]\s+", re.IGNORECASE
)


def resolve_data_root(cli_dir: str | None) -> str:
    if cli_dir:
        return os.path.expanduser(cli_dir.strip())
    env_root = os.environ.get("PLUGIN_DATA", "").strip()
    if env_root:
        return os.path.expanduser(env_root)
    plugin_data_default = os.path.expanduser(
        "~/.gemini/antigravity/plugin_data/neon-hydrogen-team"
    )
    if os.path.isdir(plugin_data_default):
        return plugin_data_default
    return os.path.expanduser("~/.gemini/antigravity/neon-hydrogen-memory")


def read_jsonl(path: str) -> list[dict]:
    if not os.path.isfile(path):
        return []
    rows: list[dict] = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except Exception:
                continue
            if isinstance(obj, dict):
                rows.append(obj)
    return rows


def summarize_runs(runs_path: str) -> dict:
    raw_rows = read_jsonl(runs_path)
    by_conv: dict[str, dict] = {}
    conv_row_counts: dict[str, int] = {}
    anon_rows: list[dict] = []

    for idx, row in enumerate(raw_rows):
        cid = str(row.get("conversationId") or "").strip()
        if not cid:
            anon_rows.append(row)
            continue
        conv_row_counts[cid] = conv_row_counts.get(cid, 0) + 1
        prev = by_conv.get(cid)
        if prev is None:
            by_conv[cid] = {**row, "_idx": idx}
        else:
            prev_key = (str(prev.get("timestamp") or ""), int(prev["_idx"]))
            cur_key = (str(row.get("timestamp") or ""), idx)
            if cur_key >= prev_key:
                by_conv[cid] = {**row, "_idx": idx}

    deduped: list[dict] = []
    total_turns = 0
    for cid, row in by_conv.items():
        turns = max(int(row.get("turns") or 1), conv_row_counts[cid])
        total_turns += turns
        deduped.append(row)
    for row in anon_rows:
        total_turns += int(row.get("turns") or 1)
        deduped.append(row)

    totals = {
        "swarm_adds": 0,
        "swarm_kills": 0,
        "model_switches": 0,
        "tool_errors": 0,
        "api_retries": 0,
    }
    for row in deduped:
        for key in totals:
            totals[key] += int(row.get(key) or 0)

    convs = len(deduped)
    denom_convs = convs or 1
    rates_per_conv = {
        k: round(v / denom_convs, 2) for k, v in totals.items()
    }
    return {
        "raw_rows": len(raw_rows),
        "unique_conversations": convs,
        "total_turns": total_turns,
        "totals": totals,
        "per_conversation": rates_per_conv,
    }


def summarize_lessons(learning_dir: str) -> dict:
    lessons = read_jsonl(os.path.join(learning_dir, "lessons.jsonl"))
    wins = 0
    fixes = 0
    pinned = 0
    multi_hit = 0
    for rec in lessons:
        tag = str(rec.get("tag") or "").upper()
        if tag == "WIN":
            wins += 1
        elif tag == "FIX":
            fixes += 1
        if rec.get("pinned"):
            pinned += 1
        if int(rec.get("hits") or 1) > 1:
            multi_hit += 1

    playbook_wins = 0
    playbook_fixes = 0
    playbook_path = os.path.join(learning_dir, "playbook.md")
    if os.path.isfile(playbook_path):
        with open(playbook_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                m = PLAYBOOK_LINE_RE.match(line)
                if m:
                    if m.group(1).upper() == "WIN":
                        playbook_wins += 1
                    else:
                        playbook_fixes += 1

    return {
        "total": len(lessons),
        "wins": wins,
        "fixes": fixes,
        "pinned": pinned,
        "multi_hit": multi_hit,
        "global_playbook": {
            "total": playbook_wins + playbook_fixes,
            "wins": playbook_wins,
            "fixes": playbook_fixes,
        },
    }


def _has_checkpoint_noise(text: str) -> bool:
    return (
        "<SYSTEM_MESSAGE>" in text
        or "[Auto-Recalled Memory" in text
        or "Accounts connected for installed plugins:" in text
        or any(line.startswith("Created At:") for line in text.splitlines())
    )


def summarize_checkpoints(checkpoints_dir: str) -> dict:
    if not os.path.isdir(checkpoints_dir):
        return {
            "workspaces": 0,
            "with_latest": 0,
            "source_state_md": 0,
            "source_transcript": 0,
            "source_unknown": 0,
            "noisy_workspaces": [],
        }

    workspaces = 0
    with_latest = 0
    source_state_md = 0
    source_transcript = 0
    source_unknown = 0
    noisy_workspaces: list[str] = []

    for entry in sorted(os.listdir(checkpoints_dir)):
        ws_dir = os.path.join(checkpoints_dir, entry)
        if not os.path.isdir(ws_dir):
            continue
        workspaces += 1

        latest_path = os.path.join(ws_dir, "latest.md")
        if os.path.isfile(latest_path):
            with_latest += 1
            with open(latest_path, "r", encoding="utf-8", errors="replace") as f:
                latest_text = f.read()
            if _has_checkpoint_noise(latest_text):
                noisy_workspaces.append(entry)

        history_rows = read_jsonl(os.path.join(ws_dir, "history.jsonl"))
        if history_rows:
            src = str(history_rows[-1].get("source") or "").lower()
            if src == "state.md":
                source_state_md += 1
            elif src == "transcript":
                source_transcript += 1
            else:
                source_unknown += 1
        elif os.path.isfile(latest_path):
            source_unknown += 1

    return {
        "workspaces": workspaces,
        "with_latest": with_latest,
        "source_state_md": source_state_md,
        "source_transcript": source_transcript,
        "source_unknown": source_unknown,
        "noisy_workspaces": noisy_workspaces,
    }


def build_report(data_root: str) -> dict:
    learning_dir = os.path.join(data_root, "learning")
    checkpoints_dir = os.path.join(data_root, "checkpoints")
    return {
        "data_root": data_root,
        "runs": summarize_runs(os.path.join(learning_dir, "runs.jsonl")),
        "lessons": summarize_lessons(learning_dir),
        "checkpoints": summarize_checkpoints(checkpoints_dir),
    }


def format_human_report(report: dict) -> str:
    runs = report["runs"]
    totals = runs["totals"]
    rates = runs["per_conversation"]
    lessons = report["lessons"]
    gp = lessons["global_playbook"]
    ckpt = report["checkpoints"]
    noisy = ckpt["noisy_workspaces"]
    noisy_str = ", ".join(noisy) if noisy else "none"

    lines = [
        f"neon-hydrogen-team report ({report['data_root']})",
        f"Runs: {runs['unique_conversations']} unique conversations, "
        f"{runs['total_turns']} Stop turns (raw rows: {runs['raw_rows']})",
        "Swarm & Errors (totals / per-conv): "
        f"adds={totals['swarm_adds']} ({rates['swarm_adds']}), "
        f"kills={totals['swarm_kills']} ({rates['swarm_kills']}), "
        f"model_switches={totals['model_switches']} ({rates['model_switches']}), "
        f"tool_errors={totals['tool_errors']} ({rates['tool_errors']}), "
        f"api_retries={totals['api_retries']} ({rates['api_retries']})",
        f"Lessons: {lessons['total']} total "
        f"([WIN]={lessons['wins']}, [FIX]={lessons['fixes']}), "
        f"pinned={lessons['pinned']}, multi_hit={lessons['multi_hit']} | "
        f"Global Playbook: {gp['total']} ([WIN]={gp['wins']}, [FIX]={gp['fixes']})",
        f"Checkpoints: {ckpt['workspaces']} workspaces "
        f"(latest={ckpt['with_latest']}, state.md={ckpt['source_state_md']}, "
        f"transcript={ckpt['source_transcript']}, unknown={ckpt['source_unknown']}) | "
        f"noisy={len(noisy)} ({noisy_str})",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Summarize neon-hydrogen-team telemetry, lessons, and checkpoint health."
    )
    parser.add_argument(
        "--data-dir",
        help="Path to plugin data directory (overrides $PLUGIN_DATA and defaults).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON instead of human-readable summary.",
    )
    args = parser.parse_args()

    data_root = resolve_data_root(args.data_dir)
    report = build_report(data_root)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(format_human_report(report))


if __name__ == "__main__":
    main()
