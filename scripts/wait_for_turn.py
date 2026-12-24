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
  ERROR <reason>     5   bad --role, unreadable config.json, or your last message file is
                         misnamed: fix it, then run the command again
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
    # utf-8-sig: Windows PowerShell 5.1 puts a BOM in front of the UTF-8 files it writes
    return json.loads((CONV / "config.json").read_text(encoding="utf-8-sig"))


def error(reason: str) -> int:
    print(f"ERROR {reason}", flush=True)
    return 5


def messages(names: tuple) -> list:
    """Valid messages, oldest first. A file addressed to nobody in names is not valid."""
    out = []
    for f in MSG_DIR.glob("*.md"):
        m = NAME_RE.match(f.name)
        if m and m.group(3).lower() in names:
            out.append((int(m.group(1)), m.group(2).lower(), m.group(3).lower(), m.group(4).lower(), f))
    return sorted(out)


def misnamed(msgs: list) -> list:
    """Numbered files newer than the last valid message: nobody would ever wake up for them."""
    last = msgs[-1][0] if msgs else 0
    return sorted(f.name for f in MSG_DIR.glob("[0-9]*") if int(re.match("[0-9]+", f.name).group()) > last)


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
        return "DONE.md present (conversation closed; read it for the outcome)"
    if msgs and msgs[-1][3] == "done":
        return f"latest message {msgs[-1][4].name} is type done"
    return None


def status(cfg: dict, names: tuple) -> None:
    msgs = messages(names)
    print(f"folder   {CONV}")
    print(f"goal     {cfg.get('goal', '?')}")
    print(f"messages {len(msgs)}  (max rounds {cfg.get('max_rounds', '?')})")
    if msgs:
        n, frm, to, typ, f = msgs[-1]
        print(f"latest   {f.name}  -> turn: {to}")
    else:
        print(f"latest   none  -> turn: {cfg.get('builder', 'builder')} (starts the work)")
    print(f"stopped  {stop_reason(msgs) or 'no'}")
    for name in misnamed(msgs):
        print(f"misnamed {name}  (wakes nobody until it is renamed)")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--role", help="your name in the conversation, e.g. claude or gemini")
    p.add_argument("--interval", type=int, help="seconds between checks (default: from config.json)")
    p.add_argument("--max-wait", type=float, default=0, help="minutes; 0 = wait forever")
    p.add_argument("--status", action="store_true")
    a = p.parse_args()

    try:
        cfg = load_config()
    except (OSError, ValueError) as e:
        return error(f"cannot read {CONV / 'config.json'}: {e}")
    names = (cfg.get("builder"), cfg.get("reviewer"))
    if a.status:
        status(cfg, names)
        return 0
    if not a.role:
        p.error("--role is required")
    role = a.role.lower()
    if role not in names:
        return error(f"--role {role} is not in config.json (builder: {names[0]}, reviewer: {names[1]})")
    interval = cfg.get("interval_seconds", 30) if a.interval is None else a.interval
    max_msgs = int(cfg.get("max_rounds", 5)) * 2
    deadline = time.time() + a.max_wait * 60 if a.max_wait > 0 else None

    while True:
        msgs = messages(names)
        reason = stop_reason(msgs)
        if reason:
            print(f"STOP {reason}", flush=True)
            return 3
        turn = msgs[-1][2] if msgs else names[0]
        # A newer numbered file while it is still my turn is my own reply, misnamed.
        bad = misnamed(msgs) if turn == role else []
        if bad:
            return error(f"{', '.join(bad)} in messages/ wakes nobody. If it is your message, rename it to "
                         f"NNNN-<from>-to-<to>-<type>.md (names: {names[0]}, {names[1]}; type with _ not -); "
                         f"if not, move it out of messages/. Then run this command again")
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
        time.sleep(interval)


if __name__ == "__main__":
    sys.exit(main())
