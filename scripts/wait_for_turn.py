"""Sleep until it is <role>'s turn in the AI conversation, then exit with one status line.

Run by each AI from its own app. The process only touches the local disk while it
waits, so the AI spends no tokens until the script exits.

  python wait_for_turn.py --role claude                 # block until my turn
  python wait_for_turn.py --role gemini --max-wait 10   # give up after 10 min (TIMEOUT)
  python wait_for_turn.py --status                      # print state and exit

Message files live in ../messages and are named  NNNN-<from>-to-<to>-<type>.md
The newest message decides whose turn it is: if it is addressed to <role>, it is
<role>'s turn.

Output (first word) and exit code:
  YOUR_TURN <path>   0   newest message is for you: read it and reply
  TIMEOUT            2   --max-wait passed with no turn: run the command again
  STOP <reason>      3   STOP or DONE.md exists, the newest message is type done, or a new
                         conversation took the place of this one
  LIMIT <n>          4   max_rounds reached: write the final summary, then stop
  ERROR <reason>     5   bad --role, unusable config.json, or your last message wakes nobody
                         (name, number, or empty file): fix it, then run the command again
"""
import argparse
import json
import re
import sys
import time
from collections import namedtuple
from pathlib import Path

CONV = Path(__file__).resolve().parent.parent
MSG_DIR = CONV / "messages"
NAME_RE = re.compile(r"^(\d{4})-([a-z0-9]+)-to-([a-z0-9]+)-([a-z0-9_]+)\.md$", re.I)
Message = namedtuple("Message", "num sender to type path")


def error(reason: str) -> int:
    print(f"ERROR {reason}", flush=True)
    return 5


def read_config(retry: bool = True) -> dict:
    """Read config.json. Setup may be writing it right now, so try twice before giving up."""
    try:
        # utf-8-sig: Windows PowerShell 5.1 puts a BOM in front of the UTF-8 files it writes
        return json.loads((CONV / "config.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        if not retry:
            raise
    time.sleep(2)
    return read_config(retry=False)


def messages(files: list, names: tuple) -> list:
    """Valid messages, oldest first. The recipient must be in names and not be the sender."""
    out = []
    for f in files:
        m = NAME_RE.match(f.name)
        if m:
            sender, to, type_ = (g.lower() for g in m.groups()[1:])
            if to in names and to != sender:
                out.append(Message(int(m.group(1)), sender, to, type_, f))
    return sorted(out)


def misnamed(files: list, msgs: list) -> list:
    """Numbered files that wake nobody: a bad name, or the number of the message they answer."""
    last = msgs[-1] if msgs else None
    bad = [f.name for f in files if int(re.match("[0-9]+", f.name).group()) > (last.num if last else 0)]
    return sorted(bad + [m.path.name for m in msgs if m.num == last.num and m.sender == last.to])


def rounds(msgs: list, builder: str) -> int:
    """One round = a builder message and the reviewer's reply to it."""
    return sum(m.to == builder for m in msgs)


def size(path: Path) -> int:
    """Size in bytes, or -1 if the file is gone: renamed, or moved away by setup."""
    try:
        return path.stat().st_size
    except OSError:
        return -1


def stable(path: Path, wait: float = 1.5) -> bool:
    """True if the file stopped growing, i.e. the other AI finished writing it."""
    before = size(path)
    time.sleep(wait)
    return before > 0 and size(path) == before


def stop_reason(msgs: list):
    # STOP.txt is what Windows Explorer creates when it hides file extensions
    if (CONV / "STOP").exists() or (CONV / "STOP.txt").exists():
        return "STOP file present (user stopped the conversation)"
    if (CONV / "DONE.md").exists():
        return "DONE.md present (conversation closed; read it for the outcome)"
    if msgs and msgs[-1].type == "done":
        return f"latest message {msgs[-1].path.name} is type done"
    return None


def status(goal: str, msgs: list, bad: list, builder: str, max_rounds: int) -> None:
    print(f"folder   {CONV}")
    print(f"goal     {goal}")
    print(f"messages {len(msgs)}  (rounds {rounds(msgs, builder)} of {max_rounds})")
    if msgs:
        print(f"latest   {msgs[-1].path.name}  -> turn: {msgs[-1].to}")
    else:
        print(f"latest   none  -> turn: {builder} (starts the work)")
    print(f"stopped  {stop_reason(msgs) or 'no'}")
    for name in bad:
        print(f"misnamed {name}  (wakes nobody until it is renamed)")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--role", help="your name in the conversation, e.g. claude or gemini")
    p.add_argument("--interval", type=int, help="seconds between checks (default: from config.json)")
    p.add_argument("--max-wait", type=float, default=0, help="minutes; 0 = wait forever")
    p.add_argument("--status", action="store_true")
    a = p.parse_args()

    role = (a.role or "").lower()
    deadline = time.time() + a.max_wait * 60 if a.max_wait > 0 else None
    created = None
    while True:
        # Read all of it on every check: setup can change the settings or replace the folder while we wait.
        # The file list comes first, so that new messages never meet the config of an old conversation.
        files = list(MSG_DIR.glob("[0-9]*"))
        try:
            cfg = read_config()
            builder, reviewer = cfg["builder"].lower(), cfg["reviewer"].lower()
            max_rounds = int(cfg.get("max_rounds", 5))
            interval = max(1, a.interval or int(cfg.get("interval_seconds", 30)))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            return error(f"cannot use {CONV / 'config.json'}: {e!r}")

        msgs = messages(files, (builder, reviewer))
        bad = misnamed(files, msgs)
        if a.status:
            status(cfg.get("goal", "?"), msgs, bad, builder, max_rounds)
            return 0

        created = created or cfg.get("created")
        replaced = cfg.get("created") != created
        reason = "a new conversation took the place of this one" if replaced else stop_reason(msgs)
        if reason:
            print(f"STOP {reason}", flush=True)
            return 3
        if role not in (builder, reviewer):
            return error(f"--role {a.role} is not in config.json (builder: {builder}, reviewer: {reviewer})")

        last = msgs[-1] if msgs else None
        if last and last.to != role and size(last.path) == 0:  # not for me, so I wrote it
            return error(f"{last.path.name} is empty, so it wakes nobody. Write your message into it, "
                         f"then run this command again")
        if role == (last.to if last else builder):
            if bad:
                return error(f"{', '.join(bad)} wakes nobody. A message is named NNNN-<from>-to-<to>-<type>.md: "
                             f"NNNN is the newest number + 1, the names are {builder} and {reviewer}, "
                             f"the type has _ and no -. Rename the file if it is yours, otherwise move it "
                             f"out of messages/. Then run this command again")
            if not last:
                print("YOUR_TURN (no messages yet: do the work, then write 0001)", flush=True)
                return 0
            if stable(last.path):
                done = rounds(msgs, builder)
                if role == builder and done >= max_rounds and last.type != "approved":
                    print(f"LIMIT {done} rounds done without approval (max_rounds {max_rounds}); "
                          f"last message {last.path}", flush=True)
                    return 4
                print(f"YOUR_TURN {last.path}", flush=True)
                return 0

        left = deadline - time.time() if deadline else interval
        if left <= 0:
            print("TIMEOUT no new message for you yet; run the same command again", flush=True)
            return 2
        time.sleep(min(interval, left))


if __name__ == "__main__":
    sys.exit(main())
