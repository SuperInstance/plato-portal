"""superinstance: look at, check, run and pack rigs."""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path
from typing import Any

from .exceptions import SuperInstanceError
from .parts import BUILT_IN, find, installed
from .rig import Rig, RigError

MARKS = {"ok": "+", "working": "~", "waiting": ".", "quiet": "?", "failed": "!"}


def show_parts(name: str | None) -> int:
    if name:
        part = find(name)
        print((part.__doc__ or name).strip())
        print()
        print("  in:      ", ", ".join([*part.inputs, *(f"[{p}]" for p in part.optional)]) or "-")
        print("  out:     ", ", ".join(part.outputs) or "-")
        for key, default in part.settings.items():
            print(f"  setting:  {key} = {default!r}")
        return 0
    offered = installed()
    for each in [*BUILT_IN, *sorted(offered)]:
        try:
            says = (find(each).__doc__ or "").strip().splitlines()[0:1]
        except ImportError:  # left out when this folder was packed
            says = ["(not in this folder)"]
        except RigError as error:
            says = [f"({error})"]
        print(f"  {each:<12}{says[0] if says else ''}")
    return 0


def check(path: str) -> int:
    rig = Rig.load(path)
    print(f"{rig.name}: {' -> '.join(rig.order()) or 'empty'}")
    loose = rig.loose_ends()
    if loose:
        raise RigError(f"nothing leads to {', '.join(loose)}")
    needs = sorted({n for id in rig.order() for n in rig.part(id).needs})
    if needs:
        print("needs:", ", ".join(needs))
    print("ready to sail")
    return 0


def board(rig: Rig) -> str:
    """The dashboard: one line for each part."""
    lines = []
    for row in rig.status():
        said = "  ".join(f"{k}={_short(v)}" for k, v in row["says"].items())
        lines.append(
            f"  {MARKS[row['state']]} {row['id']:<16}{row['state']:<9}{row['error'] or said}"
        )
    return "\n".join(lines)


def _short(value: Any) -> str:
    text = f"{value:.4g}" if isinstance(value, float) else str(value).replace("\n", " ")
    return text if len(text) <= 60 else text[:57] + "..."


def run(path: str, seconds: float | None, hz: float, watch: bool, as_json: bool) -> int:
    rig = Rig.load(path)

    def look(rig: Rig) -> None:
        if watch and rig.ticks % max(1, round(hz)) == 1 % max(1, round(hz)):
            print(f"-- {rig.name}, tick {rig.ticks}\n{board(rig)}", flush=True)

    with contextlib.suppress(KeyboardInterrupt):
        rig.run(seconds=seconds, hz=hz, after_tick=look)
    print(json.dumps(rig.view(), indent=2, default=str) if as_json else board(rig))
    return 1 if any(row["state"] == "failed" for row in rig.status()) else 0


def decide(folder: str, id: str | None, refuse: bool) -> int:
    waiting = Path(folder) / "waiting"
    if id is None:
        for file in sorted(waiting.glob("*.json"), key=lambda f: f.stat().st_mtime):
            print(f"  {file.stem}  {_short(json.loads(file.read_text(encoding='utf-8'))['value'])}")
        return 0
    if not id.isalnum() or not (waiting / f"{id}.json").is_file():
        raise RigError(f"no proposal {id} is waiting in {folder}")
    to = "refused" if refuse else "approved"
    (waiting / f"{id}.json").replace(Path(folder) / to / f"{id}.json")
    print(f"{id} {to}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="superinstance", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("parts", help="what is in the locker; with a name, all about that part")
    p.add_argument("name", nargs="?")
    p = commands.add_parser("check", help="see whether a rig fits together, without running it")
    p.add_argument("rig")
    p = commands.add_parser("run", help="run a rig until Ctrl-C")
    p.add_argument("rig")
    p.add_argument("--seconds", type=float, help="stop after so long")
    p.add_argument("--hz", type=float, default=10.0, help="ticks a second (10)")
    p.add_argument("--watch", action="store_true", help="show the board every second")
    p.add_argument("--json", action="store_true", help="end with everything there is to know")
    p = commands.add_parser("approve", help="list what waits for a person; or let one through")
    p.add_argument("folder")
    p.add_argument("id", nargs="?")
    p = commands.add_parser("refuse", help="turn down one that waits")
    p.add_argument("folder")
    p.add_argument("id")
    p = commands.add_parser("pack", help="a folder with this rig and only what it needs")
    p.add_argument("rig")
    p.add_argument("folder")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(Path(getattr(args, "rig", ".")).resolve().parent))
    try:
        if args.command == "parts":
            return show_parts(args.name)
        if args.command == "check":
            return check(args.rig)
        if args.command == "run":
            return run(args.rig, args.seconds, args.hz, args.watch, args.json)
        if args.command in ("approve", "refuse"):
            return decide(args.folder, args.id, refuse=args.command == "refuse")
        try:
            from .pack import main as pack
        except ImportError:
            raise RigError("this folder is packed already; pack from the full package") from None
        return pack(args.rig, args.folder)
    except (SuperInstanceError, OSError) as error:
        print(f"superinstance: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
