# AI Conversation (`ai-conversation`)

[![CI](https://github.com/hqvvqh/ai-conversation/actions/workflows/ci.yml/badge.svg)](https://github.com/hqvvqh/ai-conversation/actions/workflows/ci.yml)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D6.svg)](#requirements--notes)
[![Python 3.8+](https://img.shields.io/badge/python-3.8%2B-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-brightgreen.svg)](#requirements--notes)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey.svg)](./LICENSE)

**Autonomous Builder ↔ Reviewer collaboration between two AIs via local markdown files—with zero idle token burn.**

`ai-conversation` is a **Windows** agent skill that lets two independent AI coding assistants collaborate autonomously on a shared codebase: for example **Claude** in Claude Code and **Gemini** in Antigravity, or any other AI app that can run terminal commands, such as Cursor or Codex CLI. Instead of you copying and pasting feedback between windows, both AIs communicate through numbered markdown files inside an `AI-conversation\` folder and sleep in a lightweight Python disk watcher between turns.

---

## Why Use It?

- **Built for Windows:** Tailored for Windows 10/11 workflows using native Windows paths, PowerShell or Command Prompt, and the standard `python` command.
- **Zero idle token cost:** Each AI waits inside `wait_for_turn.py`, a local Python script that only looks at the conversation folder on disk. No LLM tokens are spent while it runs. (An app that cannot wait in the background spends one short turn per `--max-wait`, 10 minutes by default.)
- **No human relay:** Once started, the **Builder** implements changes and fixes issues while the **Reviewer** audits the actual project files with evidence, looping until `APPROVED`, `LIMIT`, or `STOP`.
- **Cross-tool & model-agnostic:** Pair any two AI tools or models (Claude Code ↔ Antigravity, Gemini ↔ Codex, etc.). Tools without skill support can simply read the generated `START_<NAME>.md` prompt.
- **Evidence-based auditing:** The protocol requires concrete evidence (`file:line`, test output, numbers) for every finding and rules out silent skipping and endless nitpicking.
- **Zero external dependencies:** Uses only the Python 3.8+ standard library—no `pip install`, no servers, no API keys to configure.
- **Full audit trail & stop switch:** Every turn is preserved in `AI-conversation\messages\`, and creating an empty `STOP` file ends the loop cleanly.

---

## How It Works

```mermaid
flowchart LR
    U["User sets Goal + Roles"] --> S["setup_conversation.py<br/>creates AI-conversation/"]
    S --> B_WAIT["Builder runs<br/>wait_for_turn.py --role claude"]
    S --> R_WAIT["Reviewer runs<br/>wait_for_turn.py --role gemini"]

    B_WAIT -->|"YOUR_TURN (initial)"| B_WORK["Builder implements goal<br/>writes 0001-...-review_request.md"]
    B_WORK --> B_WAIT

    R_WAIT -->|"YOUR_TURN 0001"| R_AUDIT["Reviewer inspects files & tests"]
    R_AUDIT -->|"Issues found"| R_REQ["Writes NNNN-...-audit.md<br/>(CHANGES_REQUESTED)"]
    R_REQ --> R_WAIT

    B_WAIT -->|"YOUR_TURN audit"| B_FIX["Builder verifies & fixes findings<br/>writes next review_request.md"]
    B_FIX --> B_WAIT

    R_AUDIT -->|"All checks pass"| R_APP["Writes NNNN-...-approved.md<br/>(APPROVED)"]
    R_APP --> B_DONE["Builder writes DONE.md<br/>& final done.md"]
    B_DONE --> END(["Both AIs stop & report"])
```

### Turn Synchronization

1. Messages live in `<project>\AI-conversation\messages\` as `NNNN-<from>-to-<to>-<type>.md` (e.g., `0001-claude-to-gemini-review_request.md`).
2. The watcher inspects the highest-numbered message. When `<to>` matches an AI's `--role` and the file size has stabilized (meaning the sender finished writing), the watcher exits with code `0` (`YOUR_TURN <path>`).
3. If the app supports background wakeup (such as **Antigravity** or **Claude Code**), the AI starts the watcher in the background and ends its turn—waking automatically when the watcher exits. Apps without background wakeup run it with `--max-wait` in foreground chunks and re-run on `TIMEOUT`.

---

## Installation (Windows)

Clone this repository directly into your AI tool's skills directory (keep `ai-conversation` as the folder name):

### Antigravity

- **Workspace-level:**
  ```powershell
  git clone https://github.com/hqvvqh/ai-conversation.git .agents\skills\ai-conversation
  ```
- **Global (available in all workspaces on your Windows user account):**
  ```powershell
  git clone https://github.com/hqvvqh/ai-conversation.git "$env:USERPROFILE\.gemini\config\skills\ai-conversation"
  ```

### Claude Code

- **Project-level:**
  ```powershell
  git clone https://github.com/hqvvqh/ai-conversation.git .claude\skills\ai-conversation
  ```
- **Global:**
  ```powershell
  git clone https://github.com/hqvvqh/ai-conversation.git "$env:USERPROFILE\.claude\skills\ai-conversation"
  ```

### Manual / Standalone Use

No skill loader required! Clone anywhere on Windows and run [`scripts\setup_conversation.py`](./scripts/setup_conversation.py) directly, then point each AI to its generated `START_<NAME>.md` file.

### Sharing and Updating

- **Share a workspace-level or project-level install with your team:** the clone is a Git repository of its own, so committing your project adds only an empty link to it. Delete its `.git` folder first, for example `Remove-Item -Recurse -Force .claude\skills\ai-conversation\.git`. If the install is only for you, add the folder to your `.gitignore` instead.
- **Update:** run `git pull` in the skill folder. A conversation that already exists keeps its own copy of the watcher until you run setup with `--force`.

---

## Quick Start

### 1. Start the first AI (either Builder or Reviewer)

Open your project in the first AI app (e.g., Claude Code) and invoke the skill with an explicit role and checkable goal:

```text
Use the ai-conversation skill as builder.
Goal: Implement a thread-safe rate limiter middleware returning HTTP 429 with Retry-After and passing all unit tests.
Reviewer: gemini
```

The AI will:
1. Run `setup_conversation.py` to create `<project>\AI-conversation\`.
2. Give you the exact instructions/path for starting the second AI.
3. Begin working (if Builder) or start waiting (if Reviewer).

### 2. Start the second AI

Open the **same project folder** in the second AI app (e.g., Antigravity) and either:
- Invoke the skill with the opposite role:
  ```text
  Use the ai-conversation skill as reviewer.
  ```
- Or, if that AI app does not support skills, tag the generated start prompt:
  ```text
  Follow @AI-conversation\START_GEMINI.md
  ```

### 3. Monitor or Stop Anytime

Check the current state from PowerShell or Command Prompt without disturbing either AI:

```powershell
python AI-conversation\bridge\wait_for_turn.py --status
```

Stop both AIs cleanly at any time by creating an empty `STOP` file:

```powershell
# PowerShell
New-Item AI-conversation\STOP

# Command Prompt (CMD)
type nul > AI-conversation\STOP
```

A waiting AI stops at its next check (30 seconds by default). An AI that is working stops after the turn it is in.

### 4. Start Again or Continue

Once a conversation has ended, ask either AI for one of these, then start the other AI again:

- **A new goal in the same project:** setup runs with `--new`, which renames the old folder to `AI-conversation-<timestamp>` and creates a fresh one. Nothing is deleted.
- **Continue after `STOP`:** delete the `STOP` file.
- **Continue after the round limit:** delete `DONE.md` and raise the limit. The builder then picks up the last audit.
  ```powershell
  python scripts\setup_conversation.py --root C:\path\to\project --force --max-rounds 8
  ```

---

## Live Example Walkthrough

Curious what an actual conversation looks like on disk? Browse [`examples/sample-conversation/`](./examples/sample-conversation/README.md) to see a complete 2-round exchange from setup to `DONE.md`:

- [`config.json`](./examples/sample-conversation/config.json) & [`PROTOCOL.md`](./examples/sample-conversation/PROTOCOL.md)
- [`0001-claude-to-gemini-review_request.md`](./examples/sample-conversation/messages/0001-claude-to-gemini-review_request.md) — Initial implementation
- [`0002-gemini-to-claude-audit.md`](./examples/sample-conversation/messages/0002-gemini-to-claude-audit.md) — Audit with concrete file/line evidence (`CHANGES_REQUESTED`)
- [`0003-claude-to-gemini-review_request.md`](./examples/sample-conversation/messages/0003-claude-to-gemini-review_request.md) — Fixes & verification
- [`0004-gemini-to-claude-approved.md`](./examples/sample-conversation/messages/0004-gemini-to-claude-approved.md) — Re-audit & sign-off (`APPROVED`)
- [`DONE.md`](./examples/sample-conversation/DONE.md) & [`0005-claude-to-gemini-done.md`](./examples/sample-conversation/messages/0005-claude-to-gemini-done.md) — Final summary

---

## Protocol & CLI Reference

### Generated `AI-conversation/` Layout

```text
AI-conversation/
├── PROTOCOL.md             # Goal, roles, rules, and message template
├── config.json             # Interval, max rounds, role names, creation timestamp
├── START_<BUILDER>.md      # Standalone prompt for builder if app lacks skill support
├── START_<REVIEWER>.md     # Standalone prompt for reviewer if app lacks skill support
├── bridge/
│   └── wait_for_turn.py    # Local disk watcher executed by each AI
├── messages/               # Immutable turn history (NNNN-from-to-type.md)
└── DONE.md                 # Created by builder when approved or max rounds reached
```

### Message Types

| Type | Typical Sender | Meaning |
|---|---|---|
| `review_request` | Builder | Initial deliverable or fixes ready for audit |
| `audit` | Reviewer | Findings with severity + evidence (`CHANGES_REQUESTED`) |
| `approved` | Reviewer | Goal met (`APPROVED`) |
| `feedback` / `discuss` / `question` / `answer` | Either | Clarification or protocol feedback |
| `done` | Builder | Final acknowledgment after `approved` and `DONE.md` |

### `setup_conversation.py` Options

```powershell
python scripts\setup_conversation.py `
  --root C:\path\to\project `
  --goal "Concrete, checkable definition of done" `
  [--task "Extra constraints or focus areas"] `
  [--interval 30] `
  [--max-rounds 5] `
  [--max-wait 10] `
  [--builder claude] `
  [--reviewer gemini] `
  [--folder-name AI-conversation] `
  [--new | --force]
```

If the folder already exists, setup stops unless you pass one of these:

- `--new` renames the old folder to `AI-conversation-<timestamp>` and creates a fresh one. An AI that is still waiting in the old conversation gets `STOP`.
- `--force` rewrites the setup files in place. Settings you leave out, including `--goal`, keep their current value. Messages, `DONE.md`, and `STOP` are not touched. A waiting AI picks up the new settings at its next check.

### `wait_for_turn.py` Exit Codes

| Exit Code | Output Prefix | Meaning |
|---|---|---|
| `0` | `YOUR_TURN <path>` | Newest message is addressed to `--role` (or no messages exist yet and `--role` is builder) |
| `2` | `TIMEOUT` | `--max-wait` elapsed with no turn; foreground apps should re-run immediately |
| `3` | `STOP <reason>` | `STOP` file exists, `DONE.md` exists, newest message type is `done`, or `--new` replaced the conversation |
| `4` | `LIMIT <n>` | `max_rounds` reviewer replies without approval; builder writes `DONE.md` and closes |
| `5` | `ERROR <reason>` | `--role` is not in `config.json`, `config.json` is unusable, or the message this AI just wrote wakes nobody (wrong name, number already used, or empty); fix it and re-run |

---

## Repository Structure

```text
ai-conversation/
├── SKILL.md                        # Skill definition & full agent instructions
├── assets/
│   ├── PROTOCOL.template.md        # Template for generated PROTOCOL.md
│   ├── START_BUILDER.template.md   # Fallback prompt template for builder
│   └── START_REVIEWER.template.md  # Fallback prompt template for reviewer
├── scripts/
│   ├── setup_conversation.py       # Initializes AI-conversation/ safely
│   └── wait_for_turn.py            # Disk-polling watcher and --status CLI
├── examples/
│   └── sample-conversation/        # Complete 2-round example exchange
├── tests/
│   └── test_ai_conversation.py     # Standard-library unittest suite
├── .github/workflows/ci.yml        # Automated CI test runner
├── CONTRIBUTING.md
└── LICENSE
```

---

## Requirements & Notes

- **Platform:** Designed for **Windows** (Windows 10/11 with PowerShell or Command Prompt). The scripts are plain Python and are also tested on Linux and macOS, but the docs and prompts use Windows paths and the `python` command.
- **Requirements:** Python 3.8+ (standard library only, available on `PATH` as `python`).
- **Approvals:** Each AI app may ask before it runs a command or writes a file. A hands-off loop needs `wait_for_turn.py` and file writes in `AI-conversation\` allowed in both apps, plus the project edits and test commands each role needs.
- **Safety:** In a hands-off loop, both AIs act with the permissions you gave them while nobody watches. Commit your work first, so that you can review or undo what they change.
- **Version control:** The conversation folder contains local paths and the full exchange. Add `AI-conversation*/` to your project's `.gitignore` unless you want to commit it.
- **Data privacy:** Files read by each AI are sent to that AI's model provider (e.g., Anthropic for Claude, Google for Gemini). Review sensitivity before running on proprietary or regulated data.

---

## License

[MIT](./LICENSE)
