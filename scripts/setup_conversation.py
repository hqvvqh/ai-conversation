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
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE.parent / "assets"


def fill(template: str, values: dict) -> str:
    for key, val in values.items():
        template = template.replace("{{" + key + "}}", str(val))
    return template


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
    conv = root / a.folder_name
    if a.force and (conv / "config.json").exists():
        try:
            old = json.loads((conv / "config.json").read_text(encoding="utf-8-sig"))
        except ValueError as e:
            p.error(f"cannot read the current settings: {e}. Repair {conv / 'config.json'}, "
                    f"or delete it and run setup without --force")
        p.set_defaults(goal=old["goal"], task=old["extra_task"], interval=old["interval_seconds"],
                       max_rounds=old["max_rounds"], max_wait=old["foreground_max_wait_minutes"],
                       builder=old["builder"], reviewer=old["reviewer"])
        a = p.parse_args()
    if not a.goal:
        p.error("--goal is required")

    builder, reviewer = a.builder.lower(), a.reviewer.lower()
    if builder == reviewer:
        p.error("--builder and --reviewer must differ")
    for name in (builder, reviewer):
        if not re.fullmatch("[a-z0-9]+", name):
            p.error(f"role name must be a-z and 0-9 only: {name!r}")

    if a.new and conv.exists():
        archive = conv.with_name(f"{conv.name}-{datetime.now():%Y%m%d-%H%M%S}")
        conv.rename(archive)
        print(f"ARCHIVED {archive}")
    if (conv / "config.json").exists() and not a.force:
        print(f"EXISTS {conv}  (conversation already set up; use --new to archive it and start over, "
              f"or --force to rewrite its setup files; messages are never deleted)")
        return 1

    (conv / "messages").mkdir(parents=True, exist_ok=True)
    (conv / "bridge").mkdir(exist_ok=True)
    shutil.copy2(HERE / "wait_for_turn.py", conv / "bridge" / "wait_for_turn.py")

    config = {
        "goal": a.goal,
        "extra_task": a.task,
        "interval_seconds": a.interval,
        "max_rounds": a.max_rounds,
        "foreground_max_wait_minutes": a.max_wait,
        "builder": builder,
        "reviewer": reviewer,
        "created": datetime.now().isoformat(timespec="seconds"),
    }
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
