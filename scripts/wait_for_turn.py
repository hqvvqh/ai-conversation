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
  STOP <reason>      3   STOP or DONE.md exists, or the newest message is type done
  LIMIT <n>          4   max_rounds reached: write the final summary, then stop
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

CONV = Path(__file__).resolve().parent.parent
MSG_DIR = CONV / "messages"
NAME_RE = re.compile(r"^(\d{4})-([a-z0-9]+)-to-([a-z0-9]+)-([a-z0-9_]+)\.md$", re.I)


def load_config() -> dict:
    try:
        return json.loads((CONV / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def messages() -> list:
    out = []
    for f in MSG_DIR.glob("*.md"):
        m = NAME_RE.match(f.name)
        if m:
            out.append((int(m.group(1)), m.group(2).lower(), m.group(3).lower(), m.group(4).lower(), f))
    return sorted(out)


def stable(path: Path, wait: float = 1.5) -> bool:
    """True if the file stopped growing, i.e. the other AI finished writing it."""
    try:
        size = path.stat().st_size
        time.sleep(wait)
        return size > 0 and path.stat().st_size == size
    except OSError:
        return False


def stop_reason(msgs: list):
    if (CONV / "STOP").exists():
        return "STOP file present (user stopped the conversation)"
    if (CONV / "DONE.md").exists():
        return "DONE.md present (goal reached)"
    if msgs and msgs[-1][3] == "done":
        return f"latest message {msgs[-1][4].name} is type done"
    return None


def status(cfg: dict) -> None:
    msgs = messages()
    print(f"folder   {CONV}")
    print(f"goal     {cfg.get('goal', '?')}")
    print(f"messages {len(msgs)}  (max rounds {cfg.get('max_rounds', '?')})")
    if msgs:
        n, frm, to, typ, f = msgs[-1]
        print(f"latest   {f.name}  -> turn: {to}")
    else:
        print(f"latest   none  -> turn: {cfg.get('builder', 'builder')} (starts the work)")
    print(f"stopped  {stop_reason(msgs) or 'no'}")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = load_config()
    p = argparse.ArgumentParser()
    p.add_argument("--role", help="your name in the conversation, e.g. claude or gemini")
    p.add_argument("--interval", type=int, default=cfg.get("interval_seconds", 30))
    p.add_argument("--max-wait", type=float, default=0, help="minutes; 0 = wait forever")
    p.add_argument("--status", action="store_true")
    a = p.parse_args()

    if a.status:
        status(cfg)
        return 0
    if not a.role:
        p.error("--role is required")
    role = a.role.lower()
    max_msgs = int(cfg.get("max_rounds", 5)) * 2
    deadline = time.time() + a.max_wait * 60 if a.max_wait > 0 else None

    while True:
        msgs = messages()
        reason = stop_reason(msgs)
        if reason:
            print(f"STOP {reason}", flush=True)
            return 3
        if msgs:
            n, frm, to, typ, f = msgs[-1]
            if to == role and stable(f):
                if len(msgs) >= max_msgs and role == cfg.get("builder") and typ != "approved":
                    print(f"LIMIT {len(msgs)} messages reached (max_rounds {cfg.get('max_rounds')}); "
                          f"last message {f}", flush=True)
                    return 4
                print(f"YOUR_TURN {f}", flush=True)
                return 0
        elif role == cfg.get("builder"):
            print("YOUR_TURN (no messages yet: do the work, then write 0001)", flush=True)
            return 0
        if deadline and time.time() >= deadline:
            print("TIMEOUT no new message for you yet; run the same command again", flush=True)
            return 2
        time.sleep(a.interval)


if __name__ == "__main__":
    sys.exit(main())
