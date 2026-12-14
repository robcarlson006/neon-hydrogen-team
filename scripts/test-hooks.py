#!/usr/bin/env python3
"""Self-contained unittest suite for neon-hydrogen-team v3.1.0."""

import hashlib
import json
import os
import subprocess
import tempfile
import unittest

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SCRIPTS_DIR = os.path.join(PLUGIN_DIR, "scripts")
GUARD_SCRIPT = os.path.join(SCRIPTS_DIR, "guard-neon-edits.py")
RECALL_SCRIPT = os.path.join(SCRIPTS_DIR, "session-recall.py")
STOP_SCRIPT = os.path.join(SCRIPTS_DIR, "stop-checkpoint.py")
REPORT_SCRIPT = os.path.join(SCRIPTS_DIR, "swarm-report.py")


def run_hook(script_path: str, stdin_text: str, env_extra: dict | None = None) -> dict:
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(
        ["python3", script_path],
        input=stdin_text,
        text=True,
        capture_output=True,
        env=env,
        timeout=5,
        check=True,
    )
    return json.loads(proc.stdout.strip())


def ws_hash(path: str) -> str:
    norm = os.path.realpath(os.path.abspath(path))
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]


class TestManifests(unittest.TestCase):
    def test_plugin_json(self):
        with open(os.path.join(PLUGIN_DIR, "plugin.json"), "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["name"], "neon-hydrogen-team")
        self.assertEqual(data["version"], "3.1.0")
        self.assertTrue(data["description"])
        self.assertIsInstance(data["suggestedPrompts"], list)
        self.assertGreaterEqual(len(data["suggestedPrompts"]), 3)

    def test_hooks_json_schema(self):
        with open(os.path.join(PLUGIN_DIR, "hooks.json"), "r", encoding="utf-8") as f:
            data = json.load(f)

        # PreToolUse grouped with matcher + hooks
        pre = data["neon-no-code-guard"]["PreToolUse"]
        self.assertIsInstance(pre, list)
        self.assertEqual(pre[0]["matcher"], "edit_file|write_file")
        self.assertIsInstance(pre[0]["hooks"], list)
        self.assertEqual(
            pre[0]["hooks"][0]["command"], "python3 ./scripts/guard-neon-edits.py"
        )

        # SessionStart flat array
        ss = data["neon-auto-recall"]["SessionStart"]
        self.assertIsInstance(ss, list)
        self.assertNotIn("matcher", ss[0])
        self.assertEqual(ss[0]["command"], "python3 ./scripts/session-recall.py")

        # Stop flat array
        st = data["neon-auto-checkpoint"]["Stop"]
        self.assertIsInstance(st, list)
        self.assertNotIn("matcher", st[0])
        self.assertEqual(st[0]["command"], "python3 ./scripts/stop-checkpoint.py")


class TestGuardNeonEdits(unittest.TestCase):
    def test_neon_workspace_deny(self):
        res = run_hook(
            GUARD_SCRIPT,
            json.dumps(
                {
                    "modelName": "gemini-4-neon",
                    "artifactDirectoryPath": "/tmp/artifacts",
                    "toolCall": {"args": {"Path": "/Users/dev/app/main.py"}},
                }
            ),
        )
        self.assertEqual(res["decision"], "deny")

    def test_artifact_and_tmp_allow(self):
        with tempfile.TemporaryDirectory() as tmp:
            art_dir = os.path.join(tmp, "artifacts")
            os.makedirs(art_dir, exist_ok=True)
            res1 = run_hook(
                GUARD_SCRIPT,
                json.dumps(
                    {
                        "modelName": "gemini-4-neon",
                        "artifactDirectoryPath": art_dir,
                        "toolCall": {"args": {"Path": os.path.join(art_dir, "state.md")}},
                    }
                ),
            )
            self.assertEqual(res1["decision"], "allow")

            res2 = run_hook(
                GUARD_SCRIPT,
                json.dumps(
                    {
                        "modelName": "gemini-4-neon",
                        "artifactDirectoryPath": art_dir,
                        "toolCall": {"args": {"Path": "/tmp/scratch.txt"}},
                    }
                ),
            )
            self.assertEqual(res2["decision"], "allow")

    def test_override_and_non_neon_allow(self):
        res_override = run_hook(
            GUARD_SCRIPT,
            json.dumps(
                {
                    "modelName": "gemini-4-neon",
                    "lastUserInput": "Please do this. override: code directly",
                    "toolCall": {"args": {"Path": "/Users/dev/app/main.py"}},
                }
            ),
        )
        self.assertEqual(res_override["decision"], "allow")

        for model in ("gemini-4-hydrogen-medium", "gemini-3.8-flash-medium"):
            res = run_hook(
                GUARD_SCRIPT,
                json.dumps(
                    {
                        "modelName": model,
                        "toolCall": {"args": {"Path": "/Users/dev/app/main.py"}},
                    }
                ),
            )
            self.assertEqual(res["decision"], "allow")


class TestStopAndRecallHooks(unittest.TestCase):
    def test_stop_state_md_and_retro_and_recall_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_root = os.path.join(tmp, "plugin_data")
            art_dir = os.path.join(tmp, "artifacts")
            ws_dir = os.path.join(tmp, "workspace")
            os.makedirs(art_dir, exist_ok=True)
            os.makedirs(ws_dir, exist_ok=True)

            state_md = os.path.join(art_dir, "state.md")
            with open(state_md, "w", encoding="utf-8") as f:
                f.write(
                    "# State\n\n"
                    "## Goal\nShip v2.0.0\n\n"
                    "## Swarm Retro\n"
                    "- [WIN] Contract-first split avoided merge conflicts\n"
                    "- [fix] Always run tests after merging share branches\n"
                    "- [WIN] Contract-first split avoided merge conflicts\n"
                )

            transcript_path = os.path.join(tmp, "transcript.jsonl")
            with open(transcript_path, "w", encoding="utf-8") as f:
                f.write(json.dumps({"tool": "swarm", "action": "add"}) + "\n")
                f.write(json.dumps({"role": "assistant", "text": "Done"}) + "\n")

            stop_res = run_hook(
                STOP_SCRIPT,
                json.dumps(
                    {
                        "modelName": "gemini-4-neon",
                        "workspacePaths": [ws_dir],
                        "conversationId": "conv-1",
                        "artifactDirectoryPath": art_dir,
                        "transcriptPath": transcript_path,
                        "terminationReason": "completed",
                        "fullyIdle": True,
                    }
                ),
                env_extra={"PLUGIN_DATA": data_root},
            )
            self.assertEqual(stop_res, {})

            key = ws_hash(ws_dir)
            latest_md = os.path.join(data_root, "checkpoints", key, "latest.md")
            history_jsonl = os.path.join(data_root, "checkpoints", key, "history.jsonl")
            lessons_jsonl = os.path.join(data_root, "learning", "lessons.jsonl")
            playbook_md = os.path.join(data_root, "learning", "playbook.md")
            runs_jsonl = os.path.join(data_root, "learning", "runs.jsonl")

            self.assertTrue(os.path.isfile(latest_md))
            self.assertTrue(os.path.isfile(history_jsonl))
            self.assertTrue(os.path.isfile(lessons_jsonl))
            self.assertTrue(os.path.isfile(playbook_md))
            self.assertTrue(os.path.isfile(runs_jsonl))

            with open(lessons_jsonl, "r", encoding="utf-8") as f:
                lessons = [json.loads(line) for line in f if line.strip()]
            # Deduplicated: 2 unique lessons
            self.assertEqual(len(lessons), 2)

            with open(runs_jsonl, "r", encoding="utf-8") as f:
                runs = [json.loads(line) for line in f if line.strip()]
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["swarm_adds"], 1)
            self.assertEqual(runs[0]["transcript_lines"], 2)

            # Recall for Neon
            recall_res = run_hook(
                RECALL_SCRIPT,
                json.dumps(
                    {
                        "modelName": "gemini-4-neon",
                        "workspacePaths": [ws_dir],
                        "conversationId": "conv-2",
                    }
                ),
                env_extra={"PLUGIN_DATA": data_root},
            )
            msg = recall_res["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn("Ship v2.0.0", msg)
            self.assertIn("[WIN] Contract-first split avoided merge conflicts", msg)
            self.assertIn("[FIX] Always run tests after merging share branches", msg)

            # Recall skipped for Hydrogen and Flash
            for worker in ("gemini-4-hydrogen-medium", "gemini-3.8-flash-medium"):
                worker_res = run_hook(
                    RECALL_SCRIPT,
                    json.dumps(
                        {
                            "modelName": worker,
                            "workspacePaths": [ws_dir],
                        }
                    ),
                    env_extra={"PLUGIN_DATA": data_root},
                )
                self.assertEqual(worker_res, {})

    def test_stop_transcript_fallback_and_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_root = os.path.join(tmp, "plugin_data")
            ws_dir = os.path.join(tmp, "workspace")
            os.makedirs(ws_dir, exist_ok=True)

            transcript_path = os.path.join(tmp, "transcript.jsonl")
            with open(transcript_path, "w", encoding="utf-8") as f:
                f.write(
                    json.dumps({"role": "assistant", "text": "Implemented feature X."})
                    + "\n"
                )

            # Skips non-Neon
            res_h = run_hook(
                STOP_SCRIPT,
                json.dumps(
                    {
                        "modelName": "gemini-4-hydrogen-medium",
                        "workspacePaths": [ws_dir],
                        "transcriptPath": transcript_path,
                        "fullyIdle": True,
                    }
                ),
                env_extra={"PLUGIN_DATA": data_root},
            )
            self.assertEqual(res_h, {})
            self.assertFalse(os.path.exists(os.path.join(data_root, "checkpoints")))

            # Skips fullyIdle: false
            res_busy = run_hook(
                STOP_SCRIPT,
                json.dumps(
                    {
                        "modelName": "gemini-4-neon",
                        "workspacePaths": [ws_dir],
                        "transcriptPath": transcript_path,
                        "fullyIdle": False,
                    }
                ),
                env_extra={"PLUGIN_DATA": data_root},
            )
            self.assertEqual(res_busy, {})
            self.assertFalse(os.path.exists(os.path.join(data_root, "checkpoints")))

            # Writes transcript fallback when Neon + fullyIdle: true
            res_ok = run_hook(
                STOP_SCRIPT,
                json.dumps(
                    {
                        "modelName": "gemini-4-neon",
                        "workspacePaths": [ws_dir],
                        "lastUserInput": "Build feature X",
                        "transcriptPath": transcript_path,
                        "fullyIdle": True,
                    }
                ),
                env_extra={"PLUGIN_DATA": data_root},
            )
            self.assertEqual(res_ok, {})
            latest_md = os.path.join(
                data_root, "checkpoints", ws_hash(ws_dir), "latest.md"
            )
            with open(latest_md, "r", encoding="utf-8") as f:
                content = f.read()
            self.assertIn("Build feature X", content)
            self.assertIn("Implemented feature X.", content)

    def test_fail_open_on_corrupt_stdin_and_missing_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run_hook(STOP_SCRIPT, "{not-valid-json"), {})
            self.assertEqual(run_hook(RECALL_SCRIPT, "{not-valid-json"), {})
            self.assertEqual(
                run_hook(
                    RECALL_SCRIPT,
                    json.dumps({"modelName": "gemini-4-neon", "workspacePaths": [tmp]}),
                    env_extra={"PLUGIN_DATA": os.path.join(tmp, "empty_data")},
                ),
                {},
            )

    def test_sha256_checkpoint_dedup_and_resume_preservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_root = os.path.join(tmp, "plugin_data")
            art_dir = os.path.join(tmp, "artifacts")
            ws_dir = os.path.join(tmp, "workspace")
            os.makedirs(art_dir, exist_ok=True)
            os.makedirs(ws_dir, exist_ok=True)

            long_body = "A" * 4200
            resume_block = "## ▶ RESUME HERE\nContinue with W2 verification."
            state_md = os.path.join(art_dir, "state.md")
            with open(state_md, "w", encoding="utf-8") as f:
                f.write(f"# State\n\n## Details\n{long_body}\n\n{resume_block}\n")

            payload = {
                "modelName": "gemini-4-neon",
                "workspacePaths": [ws_dir],
                "conversationId": "conv-dedup-1",
                "artifactDirectoryPath": art_dir,
                "fullyIdle": True,
            }
            self.assertEqual(
                run_hook(STOP_SCRIPT, json.dumps(payload), {"PLUGIN_DATA": data_root}),
                {},
            )
            # Second Stop with identical state.md should NOT append duplicate history row
            self.assertEqual(
                run_hook(STOP_SCRIPT, json.dumps(payload), {"PLUGIN_DATA": data_root}),
                {},
            )

            key = ws_hash(ws_dir)
            ckpt_dir = os.path.join(data_root, "checkpoints", key)
            latest_md = os.path.join(ckpt_dir, "latest.md")
            history_jsonl = os.path.join(ckpt_dir, "history.jsonl")
            last_hash = os.path.join(ckpt_dir, ".last-hash")

            self.assertTrue(os.path.isfile(last_hash))
            with open(latest_md, "r", encoding="utf-8") as f:
                latest_text = f.read().strip()
            self.assertLessEqual(len(latest_text), 4000)
            self.assertIn("## ▶ RESUME HERE", latest_text)
            self.assertIn("Continue with W2 verification.", latest_text)

            with open(history_jsonl, "r", encoding="utf-8") as f:
                rows = [json.loads(line) for line in f if line.strip()]
            self.assertEqual(len(rows), 1)

            # Mutating state.md appends a second history row
            with open(state_md, "w", encoding="utf-8") as f:
                f.write("# State\n\n## ▶ RESUME HERE\nAll done.\n")
            self.assertEqual(
                run_hook(STOP_SCRIPT, json.dumps(payload), {"PLUGIN_DATA": data_root}),
                {},
            )
            with open(history_jsonl, "r", encoding="utf-8") as f:
                rows_after = [json.loads(line) for line in f if line.strip()]
            self.assertEqual(len(rows_after), 2)

    def test_pinned_hits_ranking_v2_compat_and_scoped_playbooks(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_root = os.path.join(tmp, "plugin_data")
            learning_dir = os.path.join(data_root, "learning")
            os.makedirs(learning_dir, exist_ok=True)

            # Seed legacy v2 lessons.jsonl lacking hits/pinned/first_seen/last_seen
            legacy_lessons_path = os.path.join(learning_dir, "lessons.jsonl")
            with open(legacy_lessons_path, "w", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "timestamp": "2026-01-01T00:00:00Z",
                            "conversationId": "conv-v2",
                            "workspaceKey": "otherws12345",
                            "tag": "WIN",
                            "text": "Legacy v2 lesson from another workspace",
                        }
                    )
                    + "\n"
                )

            art_dir = os.path.join(tmp, "artifacts")
            ws_dir = os.path.join(tmp, "workspace")
            os.makedirs(art_dir, exist_ok=True)
            os.makedirs(ws_dir, exist_ok=True)
            state_md = os.path.join(art_dir, "state.md")

            with open(state_md, "w", encoding="utf-8") as f:
                f.write(
                    "# State\n\n"
                    "## Swarm Retro\n"
                    "- [WIN] Frequent unpinned lesson\n"
                    "- [FIX] Critical safety rule (pinned)\n"
                    "- [WIN] [PIN] Another pinned rule\n"
                    "- [WIN] Legacy v2 lesson from another workspace\n"
                )

            # Run 1 in conv-1
            run_hook(
                STOP_SCRIPT,
                json.dumps(
                    {
                        "modelName": "gemini-4-neon",
                        "workspacePaths": [ws_dir],
                        "conversationId": "conv-1",
                        "artifactDirectoryPath": art_dir,
                        "fullyIdle": True,
                    }
                ),
                {"PLUGIN_DATA": data_root},
            )
            # Same conversation Turn 2 should NOT double-increment hits
            run_hook(
                STOP_SCRIPT,
                json.dumps(
                    {
                        "modelName": "gemini-4-neon",
                        "workspacePaths": [ws_dir],
                        "conversationId": "conv-1",
                        "artifactDirectoryPath": art_dir,
                        "fullyIdle": True,
                    }
                ),
                {"PLUGIN_DATA": data_root},
            )

            # New conversation conv-2 with Frequent unpinned lesson re-appearing -> hits += 1
            with open(state_md, "w", encoding="utf-8") as f:
                f.write(
                    "# State\n\n"
                    "## Swarm Retro\n"
                    "- [WIN] Frequent unpinned lesson!\n"
                )
            run_hook(
                STOP_SCRIPT,
                json.dumps(
                    {
                        "modelName": "gemini-4-neon",
                        "workspacePaths": [ws_dir],
                        "conversationId": "conv-2",
                        "artifactDirectoryPath": art_dir,
                        "fullyIdle": True,
                    }
                ),
                {"PLUGIN_DATA": data_root},
            )

            with open(legacy_lessons_path, "r", encoding="utf-8") as f:
                records = [json.loads(line) for line in f if line.strip()]
            by_text = {r["text"]: r for r in records}
            self.assertEqual(by_text["Frequent unpinned lesson"]["hits"], 2)
            self.assertFalse(by_text["Frequent unpinned lesson"]["pinned"])
            self.assertTrue(by_text["Critical safety rule"]["pinned"])
            self.assertTrue(by_text["Another pinned rule"]["pinned"])
            self.assertEqual(
                by_text["Legacy v2 lesson from another workspace"]["hits"], 2
            )

            key = ws_hash(ws_dir)
            ws_playbook = os.path.join(data_root, "checkpoints", key, "playbook.md")
            global_playbook = os.path.join(learning_dir, "playbook.md")
            self.assertTrue(os.path.isfile(ws_playbook))
            self.assertTrue(os.path.isfile(global_playbook))

            with open(global_playbook, "r", encoding="utf-8") as f:
                gp_text = f.read()
            # Pinned items rank ahead of unpinned items even with hits=2
            pin_pos = gp_text.index("Critical safety rule (pinned)")
            freq_pos = gp_text.index("Frequent unpinned lesson (×2)")
            self.assertLess(pin_pos, freq_pos)

            # Session recall injects workspace playbook and deduplicates global playbook
            recall_res = run_hook(
                RECALL_SCRIPT,
                json.dumps(
                    {
                        "modelName": "auto",
                        "workspacePaths": [ws_dir],
                        "conversationId": "conv-3",
                    }
                ),
                {"PLUGIN_DATA": data_root},
            )
            msg = recall_res["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn(f"## Workspace Playbook ({key})", msg)
            self.assertIn("## Swarm Playbook (Top Lessons)", msg)
            self.assertIn("Legacy v2 lesson from another workspace", msg)
            # Workspace lessons appear in workspace playbook, deduplicated from global playbook section
            global_section = msg.split("## Swarm Playbook (Top Lessons)")[1]
            self.assertNotIn("Critical safety rule", global_section)
            self.assertNotIn("Frequent unpinned lesson", global_section)
            self.assertIn("Legacy v2 lesson from another workspace", global_section)

    def test_transcript_metrics_api_retries_and_swarm_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_root = os.path.join(tmp, "plugin_data")
            ws_dir = os.path.join(tmp, "workspace")
            os.makedirs(ws_dir, exist_ok=True)
            transcript_path = os.path.join(tmp, "transcript.jsonl")
            with open(transcript_path, "w", encoding="utf-8") as f:
                f.write(json.dumps({"tool": "swarm", "action": "add"}) + "\n")
                f.write(json.dumps({"tool": "swarm", "action": "model"}) + "\n")
                f.write(json.dumps({"tool": "swarm", "action": "kill"}) + "\n")
                f.write("WARN api error (attempt 1/3): HTTP 503\n")
                f.write("WARN transport error while streaming\n")
                f.write(json.dumps({"isError": True, "message": "boom"}) + "\n")
                f.write(json.dumps({"status": "error", "message": "failed"}) + "\n")

            run_hook(
                STOP_SCRIPT,
                json.dumps(
                    {
                        "modelName": "gemini-4-neon",
                        "workspacePaths": [ws_dir],
                        "transcriptPath": transcript_path,
                        "fullyIdle": True,
                    }
                ),
                {"PLUGIN_DATA": data_root},
            )

            runs_jsonl = os.path.join(data_root, "learning", "runs.jsonl")
            with open(runs_jsonl, "r", encoding="utf-8") as f:
                run = json.loads(f.readline())
            self.assertEqual(run["swarm_adds"], 1)
            self.assertEqual(run["model_switches"], 1)
            self.assertEqual(run["swarm_kills"], 1)
            self.assertEqual(run["api_retries"], 2)
            self.assertEqual(run["tool_errors"], 2)
            self.assertEqual(run["transcript_lines"], 7)

    def test_antigravity_transcript_schema_and_noise_filtering(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_root = os.path.join(tmp, "plugin_data")
            ws_dir = os.path.join(tmp, "workspace")
            os.makedirs(ws_dir, exist_ok=True)
            transcript_path = os.path.join(tmp, "transcript.jsonl")
            entries = [
                {
                    "type": "SYSTEM_MESSAGE",
                    "content": "<SYSTEM_MESSAGE>internal</SYSTEM_MESSAGE>",
                },
                {
                    "type": "USER_INPUT",
                    "content": "User prompt text that should not be in assistant summary",
                },
                {
                    "type": "GENERIC",
                    "content": "Accounts connected for installed plugins: none",
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "content": "[Auto-Recalled Memory — neon-hydrogen-team]\nOld stuff",
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "content": "Created At: 2026-12-14T00:00:00Z",
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "response": "Clean assistant response from PLANNER_RESPONSE.",
                    "tool_calls": [
                        {
                            "name": "swarm",
                            "args": {"action": "add", "name": "coder", "model": "hydrogen"},
                        },
                        {"name": "swarm", "args": {"action": "models", "all": True}},
                        {"name": "swarm", "args": {"action": "status"}},
                        {"name": "swarm", "args": {"action": "title", "title": "t"}},
                        {"name": "swarm", "args": {"action": "model", "name": "coder"}},
                        {"name": "swarm", "args": {"action": "kill", "name": "coder"}},
                    ],
                },
                {"role": "user", "text": "Legacy user line"},
                {"text": "Legacy no-role line should be ignored"},
            ]
            with open(transcript_path, "w", encoding="utf-8") as f:
                for e in entries:
                    f.write(json.dumps(e) + "\n")

            run_hook(
                STOP_SCRIPT,
                json.dumps(
                    {
                        "modelName": "gemini-4-neon",
                        "workspacePaths": [ws_dir],
                        "conversationId": "conv-ag-1",
                        "lastUserInput": "Fix transcript noise",
                        "transcriptPath": transcript_path,
                        "fullyIdle": True,
                    }
                ),
                {"PLUGIN_DATA": data_root},
            )

            latest_md = os.path.join(
                data_root, "checkpoints", ws_hash(ws_dir), "latest.md"
            )
            with open(latest_md, "r", encoding="utf-8") as f:
                latest = f.read()
            self.assertIn("Clean assistant response from PLANNER_RESPONSE.", latest)
            self.assertNotIn("<SYSTEM_MESSAGE>", latest)
            self.assertNotIn("[Auto-Recalled Memory", latest)
            self.assertNotIn("Accounts connected for installed plugins:", latest)
            self.assertNotIn("Created At:", latest)
            self.assertNotIn("User prompt text", latest)
            self.assertNotIn("Legacy user line", latest)
            self.assertNotIn("Legacy no-role line", latest)

            runs_jsonl = os.path.join(data_root, "learning", "runs.jsonl")
            with open(runs_jsonl, "r", encoding="utf-8") as f:
                run = json.loads(f.readline())
            self.assertEqual(run["swarm_adds"], 1)
            self.assertEqual(run["swarm_kills"], 1)
            self.assertEqual(run["model_switches"], 1)

    def test_balanced_global_playbook_reserves_fix_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_root = os.path.join(tmp, "plugin_data")
            art_dir = os.path.join(tmp, "artifacts")
            ws_dir = os.path.join(tmp, "workspace")
            os.makedirs(art_dir, exist_ok=True)
            os.makedirs(ws_dir, exist_ok=True)

            retro_lines = [f"- [WIN] [PIN] Pinned win rule {i}" for i in range(1, 13)]
            retro_lines += [f"- [FIX] Unpinned fix rule {i}" for i in range(1, 5)]
            state_md = os.path.join(art_dir, "state.md")
            with open(state_md, "w", encoding="utf-8") as f:
                f.write("# State\n\n## Swarm Retro\n" + "\n".join(retro_lines) + "\n")

            run_hook(
                STOP_SCRIPT,
                json.dumps(
                    {
                        "modelName": "gemini-4-neon",
                        "workspacePaths": [ws_dir],
                        "conversationId": "conv-bal-1",
                        "artifactDirectoryPath": art_dir,
                        "fullyIdle": True,
                    }
                ),
                {"PLUGIN_DATA": data_root},
            )

            gp_path = os.path.join(data_root, "learning", "playbook.md")
            with open(gp_path, "r", encoding="utf-8") as f:
                gp_text = f.read()
            fix_lines = [l for l in gp_text.splitlines() if l.lstrip().startswith(tuple(f"{n}. [FIX]" for n in range(1, 11)))]
            win_lines = [l for l in gp_text.splitlines() if l.lstrip().startswith(tuple(f"{n}. [WIN]" for n in range(1, 11)))]
            self.assertEqual(len(fix_lines), 4)
            self.assertEqual(len(win_lines), 6)
            # Pinned items remain ordered ahead of unpinned items
            self.assertLess(gp_text.index("[WIN]"), gp_text.index("[FIX]"))

    def test_runs_jsonl_upsert_by_conversation_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_root = os.path.join(tmp, "plugin_data")
            ws_dir = os.path.join(tmp, "workspace")
            os.makedirs(ws_dir, exist_ok=True)
            t_path = os.path.join(tmp, "transcript.jsonl")
            with open(t_path, "w", encoding="utf-8") as f:
                f.write(json.dumps({"tool": "swarm", "action": "add"}) + "\n")

            payload = {
                "modelName": "gemini-4-neon",
                "workspacePaths": [ws_dir],
                "conversationId": "conv-upsert-1",
                "transcriptPath": t_path,
                "terminationReason": "turn",
                "fullyIdle": True,
            }
            run_hook(STOP_SCRIPT, json.dumps(payload), {"PLUGIN_DATA": data_root})
            with open(t_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"tool": "swarm", "action": "kill"}) + "\n")
            payload["terminationReason"] = "completed"
            run_hook(STOP_SCRIPT, json.dumps(payload), {"PLUGIN_DATA": data_root})

            payload2 = {**payload, "conversationId": "conv-upsert-2"}
            run_hook(STOP_SCRIPT, json.dumps(payload2), {"PLUGIN_DATA": data_root})

            runs_jsonl = os.path.join(data_root, "learning", "runs.jsonl")
            with open(runs_jsonl, "r", encoding="utf-8") as f:
                rows = [json.loads(line) for line in f if line.strip()]
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["conversationId"], "conv-upsert-1")
            self.assertEqual(rows[0]["turns"], 2)
            self.assertEqual(rows[0]["swarm_kills"], 1)
            self.assertEqual(rows[0]["terminationReason"], "completed")
            self.assertEqual(rows[1]["conversationId"], "conv-upsert-2")
            self.assertEqual(rows[1]["turns"], 1)

    def test_swarm_report_cli_dedup_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            learning_dir = os.path.join(tmp, "learning")
            ckpt_a = os.path.join(tmp, "checkpoints", "aaaa11112222")
            ckpt_b = os.path.join(tmp, "checkpoints", "bbbb33334444")
            os.makedirs(learning_dir, exist_ok=True)
            os.makedirs(ckpt_a, exist_ok=True)
            os.makedirs(ckpt_b, exist_ok=True)

            # Legacy multi-row runs for conv-1 + upserted row for conv-2
            with open(os.path.join(learning_dir, "runs.jsonl"), "w", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "timestamp": "2026-12-01T00:00:00Z",
                            "conversationId": "conv-1",
                            "swarm_adds": 1,
                            "swarm_kills": 0,
                            "model_switches": 0,
                            "tool_errors": 1,
                            "api_retries": 0,
                        }
                    )
                    + "\n"
                )
                f.write(
                    json.dumps(
                        {
                            "timestamp": "2026-12-01T00:05:00Z",
                            "conversationId": "conv-1",
                            "swarm_adds": 2,
                            "swarm_kills": 1,
                            "model_switches": 1,
                            "tool_errors": 1,
                            "api_retries": 2,
                        }
                    )
                    + "\n"
                )
                f.write(
                    json.dumps(
                        {
                            "timestamp": "2026-12-02T00:00:00Z",
                            "conversationId": "conv-2",
                            "turns": 3,
                            "swarm_adds": 1,
                            "swarm_kills": 1,
                            "model_switches": 0,
                            "tool_errors": 0,
                            "api_retries": 0,
                        }
                    )
                    + "\n"
                )

            with open(os.path.join(learning_dir, "lessons.jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps({"tag": "WIN", "text": "w1", "hits": 2, "pinned": True}) + "\n")
                f.write(json.dumps({"tag": "FIX", "text": "f1", "hits": 1, "pinned": False}) + "\n")
            with open(os.path.join(learning_dir, "playbook.md"), "w", encoding="utf-8") as f:
                f.write("# Swarm Playbook\n\n1. [WIN] w1 (pinned, ×2)\n2. [FIX] f1\n")

            with open(os.path.join(ckpt_a, "latest.md"), "w", encoding="utf-8") as f:
                f.write("# State\nClean checkpoint\n")
            with open(os.path.join(ckpt_a, "history.jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps({"source": "state.md"}) + "\n")
            with open(os.path.join(ckpt_b, "latest.md"), "w", encoding="utf-8") as f:
                f.write("<SYSTEM_MESSAGE>noisy</SYSTEM_MESSAGE>\n")
            with open(os.path.join(ckpt_b, "history.jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps({"source": "transcript"}) + "\n")

            proc_json = subprocess.run(
                ["python3", REPORT_SCRIPT, "--data-dir", tmp, "--json"],
                text=True,
                capture_output=True,
                timeout=5,
                check=True,
            )
            data = json.loads(proc_json.stdout)
            self.assertEqual(data["runs"]["unique_conversations"], 2)
            self.assertEqual(data["runs"]["total_turns"], 5)
            self.assertEqual(data["runs"]["totals"]["swarm_adds"], 3)
            self.assertEqual(data["runs"]["totals"]["swarm_kills"], 2)
            self.assertEqual(data["runs"]["totals"]["model_switches"], 1)
            self.assertEqual(data["lessons"]["total"], 2)
            self.assertEqual(data["lessons"]["global_playbook"]["fixes"], 1)
            self.assertEqual(data["checkpoints"]["workspaces"], 2)
            self.assertEqual(data["checkpoints"]["noisy_workspaces"], ["bbbb33334444"])

            proc_txt = subprocess.run(
                ["python3", REPORT_SCRIPT, "--data-dir", tmp],
                text=True,
                capture_output=True,
                timeout=5,
                check=True,
            )
            self.assertIn("2 unique conversations, 5 Stop turns", proc_txt.stdout)


if __name__ == "__main__":
    unittest.main()
