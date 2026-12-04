#!/usr/bin/env python3
"""Stop hook for neon-hydrogen-team (v3.0.0).

Out-of-band (zero LLM tokens) memory checkpointer and self-learning pipeline.
Runs on Stop events, writes only when modelName contains "neon" and
fullyIdle is not False, and always outputs {} so termination is never blocked.
"""

from datetime import datetime, timezone
import hashlib
import json
import os
import re
import sys
import tempfile


MAX_SUMMARY_CHARS = 4000
MAX_GLOBAL_PLAYBOOK_LESSONS = 10
MAX_WORKSPACE_PLAYBOOK_LESSONS = 8
RETRO_HEADING_RE = re.compile(r"^##\s+swarm\s+retro\b", re.IGNORECASE)
NEXT_HEADING_RE = re.compile(r"^##\s+")
LESSON_BULLET_RE = re.compile(
    r"^\s*[-*]\s*\[(WIN|FIX)\]\s*(.+?)\s*$", re.IGNORECASE
)
PIN_TOKEN_RE = re.compile(r"(?:\[pin\]|\(pinned\))", re.IGNORECASE)
RESUME_SECTION_RE = re.compile(
    r"(?im)^##\s*(?:▶\s*)?resume\s+here\b.*?(?=^##\s+|\Z)", re.DOTALL
)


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


def atomic_write_text(path: str, content: str) -> None:
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def append_jsonl(path: str, record: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_file_if_nonempty(path: str) -> str:
    if not path or not os.path.isfile(path):
        return ""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        content = f.read().strip()
    return content


def truncate_preserving_resume(text: str, max_chars: int = MAX_SUMMARY_CHARS) -> str:
    """Truncate text to max_chars while preserving any ## ▶ RESUME HERE section."""
    if len(text) <= max_chars:
        return text
    match = RESUME_SECTION_RE.search(text)
    if not match:
        return text[: max_chars - 3].rstrip() + "..."
    start, end = match.span()
    if end <= max_chars - 3:
        return text[: max_chars - 3].rstrip() + "..."
    resume_block = match.group(0).strip()
    if len(resume_block) >= max_chars - 20:
        return resume_block[: max_chars - 3].rstrip() + "..."
    rest = (text[:start] + text[end:]).strip()
    budget = max_chars - len(resume_block) - 5
    if budget > 0 and rest:
        return f"{resume_block}\n\n{rest[:budget].rstrip()}..."
    return resume_block


def extract_transcript_fallback(transcript_path: str, last_user_input: str) -> str:
    parts = []
    user_text = str(last_user_input or "").strip()
    if user_text:
        parts.append(f"## Last User Request\n{user_text[:500]}")

    assistant_snippets = []
    if transcript_path and os.path.isfile(transcript_path):
        try:
            with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()[-120:]
            for line in lines:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    entry = json.loads(stripped)
                    if isinstance(entry, dict):
                        role = str(
                            entry.get("role") or entry.get("author") or ""
                        ).lower()
                        text = (
                            entry.get("text")
                            or entry.get("content")
                            or entry.get("message")
                            or ""
                        )
                        if isinstance(text, list):
                            text = " ".join(
                                str(item.get("text", ""))
                                for item in text
                                if isinstance(item, dict)
                            )
                        text = str(text).strip()
                        if text and (role in ("assistant", "model") or not role):
                            assistant_snippets.append(text)
                        continue
                except Exception:
                    pass
                assistant_snippets.append(stripped)
        except Exception:
            pass

    if assistant_snippets:
        tail_text = "\n".join(assistant_snippets[-6:])
        parts.append(f"## Recent Summary\n{tail_text}")

    combined = "\n\n".join(parts).strip()
    return truncate_preserving_resume(combined, MAX_SUMMARY_CHARS)


def parse_retro_lessons(state_text: str) -> list[tuple[str, str, bool]]:
    if not state_text:
        return []
    in_retro = False
    lessons = []
    for line in state_text.splitlines():
        if RETRO_HEADING_RE.match(line.strip()):
            in_retro = True
            continue
        if in_retro and NEXT_HEADING_RE.match(line.strip()):
            break
        if in_retro:
            m = LESSON_BULLET_RE.match(line)
            if m:
                tag = m.group(1).upper()
                raw_text = m.group(2)
                pinned = bool(PIN_TOKEN_RE.search(raw_text))
                cleaned = PIN_TOKEN_RE.sub("", raw_text)
                text = re.sub(r"\s+", " ", cleaned).strip()
                if text:
                    lessons.append((tag, text, pinned))
    return lessons


def normalize_lesson_key(tag: str, text: str) -> str:
    norm_text = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    return f"{tag.upper()}::{norm_text}"


def normalize_lesson_record(rec: dict) -> dict | None:
    """Normalize a v2 or v3 lesson record with v3 defaults."""
    if not isinstance(rec, dict):
        return None
    tag = str(rec.get("tag") or "").upper()
    text = str(rec.get("text") or "").strip()
    if not tag or not text:
        return None
    ts = str(rec.get("timestamp") or "")
    hits_raw = rec.get("hits")
    try:
        hits = max(1, int(hits_raw)) if hits_raw is not None else 1
    except (TypeError, ValueError):
        hits = 1
    return {
        "timestamp": ts,
        "conversationId": str(rec.get("conversationId") or ""),
        "workspaceKey": str(rec.get("workspaceKey") or ""),
        "tag": tag,
        "text": text,
        "hits": hits,
        "pinned": bool(rec.get("pinned", False)),
        "first_seen": str(rec.get("first_seen") or ts),
        "last_seen": str(rec.get("last_seen") or ts),
    }


def format_playbook(
    records: list[dict], title: str, limit: int, footer: str
) -> str:
    ranked = sorted(
        records,
        key=lambda r: (
            bool(r.get("pinned", False)),
            int(r.get("hits") or 1),
            str(r.get("last_seen") or r.get("timestamp") or ""),
        ),
        reverse=True,
    )[:limit]
    lines = [title, ""]
    for idx, rec in enumerate(ranked, start=1):
        badges = []
        if rec.get("pinned"):
            badges.append("pinned")
        hits = int(rec.get("hits") or 1)
        if hits > 1:
            badges.append(f"×{hits}")
        suffix = f" ({', '.join(badges)})" if badges else ""
        lines.append(f"{idx}. [{rec['tag']}] {rec['text']}{suffix}")
    lines.append("")
    lines.append(footer)
    return "\n".join(lines) + "\n"


def load_retro_seen(seen_path: str, conversation_id: str) -> set[str]:
    if not os.path.isfile(seen_path):
        return set()
    try:
        with open(seen_path, "r", encoding="utf-8", errors="replace") as f:
            data = json.load(f)
        if isinstance(data, dict):
            prev_conv = str(data.get("conversationId") or "")
            if conversation_id and prev_conv == conversation_id:
                keys = data.get("keys")
                if isinstance(keys, list):
                    return {str(k) for k in keys}
    except Exception:
        pass
    return set()


def update_learning_lessons(
    learning_dir: str,
    ckpt_dir: str,
    new_lessons: list[tuple[str, str, bool]],
    timestamp: str,
    conversation_id: str,
    ws_key: str,
) -> None:
    if not new_lessons:
        return

    lessons_path = os.path.join(learning_dir, "lessons.jsonl")
    global_playbook_path = os.path.join(learning_dir, "playbook.md")
    ws_playbook_path = os.path.join(ckpt_dir, "playbook.md")
    seen_path = os.path.join(learning_dir, f".retro-seen-{ws_key}.json")

    records: list[dict] = []
    by_key: dict[str, dict] = {}
    if os.path.isfile(lessons_path):
        with open(lessons_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                try:
                    raw_rec = json.loads(s)
                except Exception:
                    continue
                rec = normalize_lesson_record(raw_rec)
                if not rec:
                    continue
                key = normalize_lesson_key(rec["tag"], rec["text"])
                if key not in by_key:
                    by_key[key] = rec
                    records.append(rec)

    # Deduplicate bullets within the current state.md retro block
    deduped_batch: dict[str, tuple[str, str, bool]] = {}
    for tag, text, pinned in new_lessons:
        key = normalize_lesson_key(tag, text)
        if key in deduped_batch:
            prev_tag, prev_text, prev_pinned = deduped_batch[key]
            deduped_batch[key] = (prev_tag, prev_text, prev_pinned or pinned)
        else:
            deduped_batch[key] = (tag, text, pinned)

    seen_in_conv = load_retro_seen(seen_path, conversation_id)
    updated = False

    for key, (tag, text, pinned) in deduped_batch.items():
        if key in by_key:
            existing = by_key[key]
            if key not in seen_in_conv:
                existing["hits"] = int(existing.get("hits") or 1) + 1
                existing["last_seen"] = timestamp
                updated = True
            if pinned and not existing.get("pinned"):
                existing["pinned"] = True
                updated = True
        else:
            rec = {
                "timestamp": timestamp,
                "conversationId": conversation_id,
                "workspaceKey": ws_key,
                "tag": tag,
                "text": text,
                "hits": 1,
                "pinned": pinned,
                "first_seen": timestamp,
                "last_seen": timestamp,
            }
            by_key[key] = rec
            records.append(rec)
            updated = True
        seen_in_conv.add(key)

    atomic_write_text(
        seen_path,
        json.dumps(
            {"conversationId": conversation_id, "keys": sorted(seen_in_conv)},
            ensure_ascii=False,
        )
        + "\n",
    )

    if updated or not os.path.isfile(lessons_path):
        serialized = "".join(
            json.dumps(r, ensure_ascii=False) + "\n" for r in records
        )
        atomic_write_text(lessons_path, serialized)

    atomic_write_text(
        global_playbook_path,
        format_playbook(
            records,
            "# Swarm Playbook",
            MAX_GLOBAL_PLAYBOOK_LESSONS,
            "_Ranked by pinned → hits → recency (`learning/lessons.jsonl`)._",
        ),
    )

    ws_records = [r for r in records if r.get("workspaceKey") == ws_key]
    if ws_records:
        atomic_write_text(
            ws_playbook_path,
            format_playbook(
                ws_records,
                f"# Workspace Playbook ({ws_key})",
                MAX_WORKSPACE_PLAYBOOK_LESSONS,
                f"_Scoped to workspace `{ws_key}`; ranked by pinned → hits → recency._",
            ),
        )


def scan_transcript_metrics(transcript_path: str) -> dict:
    metrics = {
        "swarm_adds": 0,
        "swarm_kills": 0,
        "model_switches": 0,
        "tool_errors": 0,
        "api_retries": 0,
        "transcript_lines": 0,
    }
    if not transcript_path or not os.path.isfile(transcript_path):
        return metrics

    try:
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                metrics["transcript_lines"] += 1
                low = line.lower()
                if '"swarm"' in low and '"add"' in low:
                    metrics["swarm_adds"] += 1
                if '"swarm"' in low and '"kill"' in low:
                    metrics["swarm_kills"] += 1
                if '"swarm"' in low and '"model"' in low:
                    metrics["model_switches"] += 1

                if (
                    "api error (attempt" in low
                    or "http 503" in low
                    or "transport error" in low
                ):
                    metrics["api_retries"] += 1
                elif (
                    '"iserror": true' in low
                    or '"iserror":true' in low
                    or '"status":"error"' in low
                    or '"status": "error"' in low
                ):
                    metrics["tool_errors"] += 1
    except Exception:
        pass
    return metrics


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
        if "neon" not in model_name or payload.get("fullyIdle") is False:
            print("{}")
            return

        data_root = get_data_root()
        ws_key = get_workspace_key(payload)
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        conversation_id = str(payload.get("conversationId") or "")
        termination_reason = str(payload.get("terminationReason") or "")
        artifact_dir = str(payload.get("artifactDirectoryPath") or "").strip()
        transcript_path = str(payload.get("transcriptPath") or "").strip()
        last_user_input = str(payload.get("lastUserInput") or "")

        state_path = os.path.join(artifact_dir, "state.md") if artifact_dir else ""
        state_text = read_file_if_nonempty(state_path)

        if state_text:
            source = "state.md"
            summary = truncate_preserving_resume(state_text, MAX_SUMMARY_CHARS)
        else:
            source = "transcript"
            summary = extract_transcript_fallback(transcript_path, last_user_input)

        ckpt_dir = os.path.join(data_root, "checkpoints", ws_key)
        if summary:
            atomic_write_text(os.path.join(ckpt_dir, "latest.md"), summary + "\n")
            summary_hash = hashlib.sha256(summary.encode("utf-8")).hexdigest()
            last_hash_path = os.path.join(ckpt_dir, ".last-hash")
            prev_hash = read_file_if_nonempty(last_hash_path)
            if summary_hash != prev_hash:
                append_jsonl(
                    os.path.join(ckpt_dir, "history.jsonl"),
                    {
                        "timestamp": timestamp,
                        "conversationId": conversation_id,
                        "workspaceKey": ws_key,
                        "source": source,
                        "terminationReason": termination_reason,
                        "summary": summary,
                    },
                )
                atomic_write_text(last_hash_path, summary_hash + "\n")

        learning_dir = os.path.join(data_root, "learning")
        retro_lessons = parse_retro_lessons(state_text)
        update_learning_lessons(
            learning_dir,
            ckpt_dir,
            retro_lessons,
            timestamp,
            conversation_id,
            ws_key,
        )

        metrics = scan_transcript_metrics(transcript_path)
        append_jsonl(
            os.path.join(learning_dir, "runs.jsonl"),
            {
                "timestamp": timestamp,
                "conversationId": conversation_id,
                "workspaceKey": ws_key,
                "terminationReason": termination_reason,
                **metrics,
            },
        )
    except Exception:
        pass

    print("{}")


if __name__ == "__main__":
    main()
