"""Create the AI-conversation folder for a builder/reviewer exchange between two AIs.

Usage:
  python setup_conversation.py --root <project folder> --goal "..." [--interval 30]
         [--task "..."] [--max-rounds 5] [--builder claude] [--reviewer gemini]
         [--folder-name AI-conversation] [--max-wait 10] [--new | --force]

An existing conversation is never overwritten unless you say how: --new archives its folder
and starts over, --force rewrites its setup files and keeps every setting you leave out.

Creates (stdlib only):
  AI-conversation/
    PROTOCOL.md          goal, roles, rules, message format (both AIs read this)
    config.json          interval, limits, roles
    messages/            the conversation, one markdown file per turn
    bridge/wait_for_turn.py   the watcher each AI runs to sleep until its turn
    START_<BUILDER>.md, START_<REVIEWER>.md   start prompts for an AI that has no skill
"""
import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE.parent / "assets"
SETTINGS = {  # command-line option: its key in config.json
    "goal": "goal",
    "task": "extra_task",
    "interval": "interval_seconds",
    "max_rounds": "max_rounds",
    "max_wait": "foreground_max_wait_minutes",
    "builder": "builder",
    "reviewer": "reviewer",
}


def fill(template: str, values: dict) -> str:
    # one pass, so {{...}} inside the user's own goal or task stays as written
    return re.sub(r"\{\{(\w+)\}\}", lambda m: str(values[m.group(1)]), template)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--root", required=True, help="project folder that will hold the conversation folder")
    p.add_argument("--goal", help="what 'done' means for this project (optional only with --force)")
    p.add_argument("--task", default="", help="extra instructions for the AIs (optional)")
    p.add_argument("--interval", type=int, default=30, help="seconds between checks")
    p.add_argument("--max-rounds", type=int, default=5, help="max builder->reviewer round trips")
    p.add_argument("--max-wait", type=int, default=10,
                   help="minutes a foreground wait call may block before returning TIMEOUT")
    p.add_argument("--builder", default="claude")
    p.add_argument("--reviewer", default="gemini")
    p.add_argument("--folder-name", default="AI-conversation")
    existing = p.add_mutually_exclusive_group()
    existing.add_argument("--new", action="store_true",
                          help="rename an existing folder to <folder-name>-<timestamp>, then create a fresh one")
    existing.add_argument("--force", action="store_true",
                          help="overwrite PROTOCOL/config/bridge of an existing folder; "
                               "settings you leave out keep their current value")
    a = p.parse_args()

    root = Path(a.root).resolve()
    conv = Path(os.path.abspath(root / a.folder_name))
    if not root.is_dir():
        p.error(f"--root is not an existing folder: {root}")
    if root not in conv.parents:
        p.error("--folder-name must be a folder inside --root")

    exists = (conv / "config.json").exists()
    created = datetime.now().isoformat(timespec="seconds")
    if exists and a.force:
        try:
            old = json.loads((conv / "config.json").read_text(encoding="utf-8-sig"))
            created = old.get("created", created)
        except (ValueError, AttributeError) as e:
            p.error(f"cannot read the current settings: {e}. Repair {conv / 'config.json'} or start over with --new")
        p.set_defaults(**{option: old[key] for option, key in SETTINGS.items() if key in old})
        a = p.parse_args()
    if not a.goal:
        p.error("--goal is required")
    if min(a.interval, a.max_rounds, a.max_wait) < 1:
        p.error("--interval, --max-rounds and --max-wait must be at least 1")

    builder, reviewer = a.builder.lower(), a.reviewer.lower()
    if builder == reviewer:
        p.error("--builder and --reviewer must differ")
    for name in (builder, reviewer):
        if not re.fullmatch("[a-z0-9]+", name):
            p.error(f"role name must be a-z and 0-9 only: {name!r}")

    if exists and a.new:
        archive = conv.with_name(f"{conv.name}-{datetime.now():%Y%m%d-%H%M%S}")
        try:
            conv.rename(archive)
        except OSError as e:
            p.error(f"cannot rename {conv}: {e}. Close the terminals and programs that use it, then try again")
        print(f"ARCHIVED {archive}")
    elif exists and not a.force:
        print(f"EXISTS {conv}  (conversation already set up; use --new to archive it and start over, "
              f"or --force to rewrite its setup files; messages are never deleted)")
        return 1

    (conv / "messages").mkdir(parents=True, exist_ok=True)
    (conv / "bridge").mkdir(exist_ok=True)
    shutil.copy2(HERE / "wait_for_turn.py", conv / "bridge" / "wait_for_turn.py")

    config = {key: getattr(a, option) for option, key in SETTINGS.items()}
    config.update(builder=builder, reviewer=reviewer, created=created)
    (conv / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")

    values = {
        "GOAL": a.goal,
        "TASK": a.task.strip() or "(none)",
        "INTERVAL": a.interval,
        "MAX_ROUNDS": a.max_rounds,
        "MAX_WAIT": a.max_wait,
        "BUILDER": builder,
        "REVIEWER": reviewer,
        "BUILDER_CAP": builder.capitalize(),
        "REVIEWER_CAP": reviewer.capitalize(),
        "CONV_DIR": str(conv),
        "PROJECT_DIR": str(root),
        "PROTOCOL_FILE": str(conv / "PROTOCOL.md"),
        "MESSAGES_DIR": str(conv / "messages"),
        "DONE_FILE": str(conv / "DONE.md"),
        "WAIT_SCRIPT": str(conv / "bridge" / "wait_for_turn.py"),
    }
    (conv / "PROTOCOL.md").write_text(
        fill((TEMPLATES / "PROTOCOL.template.md").read_text(encoding="utf-8"), values), encoding="utf-8")
    print(f"CREATED {conv}")
    print(f"PROTOCOL {conv / 'PROTOCOL.md'}")
    for role_key, name in (("BUILDER", builder), ("REVIEWER", reviewer)):
        start_file = conv / f"START_{name.upper()}.md"
        start_file.write_text(
            fill((TEMPLATES / f"START_{role_key}.template.md").read_text(encoding="utf-8"), values),
            encoding="utf-8")
        print(f"{role_key}_PROMPT {start_file}")
    print(f"WAIT_SCRIPT {conv / 'bridge' / 'wait_for_turn.py'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
