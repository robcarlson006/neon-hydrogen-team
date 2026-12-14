# Neon + Hydrogen Team (v3.1.0)

A global Antigravity plugin that makes a **Multi-Coder Swarm + Automatic Memory + Self-Learning Playbooks** workflow your default inside a single conversation.

## Quick Install (Antigravity)

**Prerequisites:** Antigravity with Gemini 4 Neon/Hydrogen, Python 3.9+, and `git`.

```bash
git clone https://github.com/robcarlson006/neon-hydrogen-team.git ~/.gemini/config/plugins/neon-hydrogen-team
```

1. Open **Antigravity Customizations → Plugins** and verify `neon-hydrogen-team` is listed and enabled.
2. To update later:

```bash
git -C ~/.gemini/config/plugins/neon-hydrogen-team pull
```

## Roles

| Model | Role | Responsibilities |
| :--- | :--- | :--- |
| **Gemini 4 Neon** | Coordinator & Architect | Runs pre-flight checks, locks shared contracts, maintains `state.md` (`## ▶ RESUME HERE` + wave table) and Swarm UI `plan.json`, reviews diffs, talks to you. Never edits workspace code directly. |
| **Hydrogen** | Coders (`coder`, or 2–4 named coders like `backend`, `frontend`, `tests`) | Implement 100% of code changes, refactors, bug fixes, and task-named unit tests from Neon's `<=30-line` spec. Uses `inherit` for single-coder/out-of-workspace tasks and `share` with serial merge-and-check gates for parallel tasks. |
| **3.8 Flash** (or `hydrogen-low` / `carbon-low`) | Fast Specialist (`flash`) | Spawned on demand for high-token/fast work: codebase scouting before planning, running builds/tests & triaging verbose logs, docs/boilerplate, and optional `swarm_monitor` stall checks. |
| **Adversarial Reviewer** | Reviewer (`reviewer`, read-only) | Fresh-eyes quality + security audit (`APPROVE` / `APPROVE WITH NITS` / `REQUEST CHANGES`, ranked `P0`/`P1`/`P2` findings, `(unverified)` tagging) before final sign-off. |

## Key v3.1.0 Features

- **Pre-Flight & Parallel Safety**: Git checks before `share`, `df -h /` + macOS `SF_DATALESS` awareness, live-data-first schema inspection, pre-wave contract commits, serial merge-and-check gates, worker liveness/duplicate-name guards, plus `fork` context inheritance and `tasks` sharded fan-out.
- **Standardized `<=30-Line` Briefs & Anti-Rot**: Enforces `Done Means Verified` (exit 0), anti-cheating assertions, task-named test files, ~25-line board hygiene, and 2-strike rotation naming both failed hypotheses.
- **Automatic 2-Layer Memory (v3.1.0)**:
  - **Hot**: `<artifactDir>/state.md` (`## ▶ RESUME HERE` preserved up to 4000 chars) + native Swarm UI `<artifactDir>/.system_generated/swarm/plan.json`.
  - **Cold**: `Stop` (`scripts/stop-checkpoint.py`) filters system/tool noise from transcript fallback, deduplicates `history.jsonl` via SHA-256 `.last-hash`, parses exact `swarm` actions (`add`/`kill`/`model`) and upserts per-conversation `runs.jsonl` rows (`turns` counter), and tracks `hits`/`pinned`/`first_seen`/`last_seen` in `lessons.jsonl` (backward-compatible with v2).
  - **Scoped & Balanced Playbooks**: Generates ranked **Global Playbook** (`learning/playbook.md`, top 10 with up to 4 `[FIX]` slots reserved) and **Workspace Playbook** (`checkpoints/<ws_key>/playbook.md`, top 8), and `SessionStart` (`scripts/session-recall.py`) injects both on Turn 1 without duplicate lessons.
- **Telemetry CLI (`scripts/swarm-report.py`)**: Zero-dependency CLI (`--data-dir`, `--json`) summarizing deduplicated conversations, Stop turns, swarm/error rates, lesson `[WIN]`/`[FIX]` balance, and checkpoint noise health.

## Files

- `plugin.json`: Plugin manifest (`3.1.0`).
- `rules/AGENTS.md`: Always-on Coordinator role lock, pre-flight, and anti-rot rules.
- `skills/neon-hydrogen-delegate/SKILL.md`: Full v3.1.0 orchestration runbook.
- `hooks.json`: Registers `PreToolUse` (`guard-neon-edits.py`), `SessionStart` (`session-recall.py`), and `Stop` (`stop-checkpoint.py`).
- `scripts/guard-neon-edits.py`: Physically prevents Neon from editing workspace code directly.
- `scripts/session-recall.py`: Injects recovered workspace checkpoint + workspace playbook + deduplicated global playbook on Neon Turn 1.
- `scripts/stop-checkpoint.py`: Atomically checkpoints `state.md` (preserving `## ▶ RESUME HERE`), filters fallback noise, deduplicates history via `.last-hash`, and updates `lessons.jsonl`, balanced global + workspace `playbook.md`, and upserted `runs.jsonl`.
- `scripts/swarm-report.py`: Zero-dependency telemetry and checkpoint health report CLI.
- `scripts/test-hooks.py`: Self-contained `unittest` suite for all hooks, manifests, and CLI.

## Verification

Run the automated hook, manifest, and CLI test suite, plus live report:

```bash
python3 ~/.gemini/config/plugins/neon-hydrogen-team/scripts/test-hooks.py -v
python3 ~/.gemini/config/plugins/neon-hydrogen-team/scripts/swarm-report.py
```

## Escape Hatch & Toggle

- **One-turn bypass**: Include `override: code directly` in your prompt if you ever want Neon to edit a file directly.
- **Toggle plugin on/off**: Open the plugin in Antigravity Customizations (`neon-hydrogen-team`) to enable or disable the entire workflow in one click.
