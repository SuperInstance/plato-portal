"""Leave ashore what the voyage does not need.

``pack`` copies a rig into a folder of its own with only the files its parts
import, and a ``run.py``. The folder runs with plain Python, without this
package installed. When the application grows, change ``rig.json`` and pack it
again.
"""

from __future__ import annotations

import ast
import importlib.util
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .parts import BUILT_IN, installed
from .rig import Rig, RigError

HERE = Path(__file__).parent
RUN = '''"""Runs the rig in this folder. Stop it with Ctrl-C."""

import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))

from superinstance.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(["run", str(here / "rig.json"), *sys.argv[1:]]))
'''


@dataclass
class Packed:
    """What went in, and what was left out."""

    files: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)
    requirements: list[str] = field(default_factory=list)
    size: int = 0
    whole: int = 0


def pack(rig_file: str | Path, folder: str | Path) -> Packed:
    rig_file, folder = Path(rig_file), Path(folder)
    if folder.exists() and any(folder.iterdir()) and not (folder / "rig.json").exists():
        raise RigError(f"{folder} has other things in it; choose an empty folder")
    data = Rig.read(rig_file)
    packed = Packed()
    wanted = {HERE / "__main__.py"}
    own: set[Path] = set()
    requirements: set[str] = set()
    offered = installed()
    for id, entry in data["parts"].items():
        name = entry["part"]
        where = BUILT_IN.get(name)
        if where:
            wanted.add(_file(where.partition(":")[0]))
        elif name in offered:
            point = offered[name]
            if point.dist is None:
                raise RigError(f"{id}: cannot tell which package offers {name}")
            requirements.add(f"{point.dist.name}=={point.dist.version}")
        elif ":" in name:
            module = name.partition(":")[0]
            spec = importlib.util.find_spec(module)
            if "." in module or spec is None or not spec.origin or spec.origin == "built-in":
                raise RigError(
                    f"{id}: {module} is not a single file next to the rig. "
                    "Make it a package that offers the part, and it goes into requirements.txt"
                )
            own.add(Path(spec.origin))
        else:
            raise RigError(f"{id}: no part is called {name!r}")

    needed = _all_imported(wanted)
    target = folder / "superinstance"
    if target.exists():
        shutil.rmtree(target)
    for file in sorted(needed):
        inside = file.relative_to(HERE)
        (target / inside).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, target / inside)
        packed.files.append(f"superinstance/{inside.as_posix()}")
    for file in sorted(own):
        shutil.copyfile(file, folder / file.name)
        packed.files.append(file.name)
    shutil.copyfile(rig_file, folder / "rig.json")
    (folder / "run.py").write_text(RUN, encoding="utf-8")
    listed = folder / "requirements.txt"
    if requirements:
        listed.write_text("\n".join(sorted(requirements)) + "\n", encoding="utf-8")
    else:
        listed.unlink(missing_ok=True)

    everything = [
        f for f in HERE.rglob("*.py") if "__pycache__" not in f.parts and f.stem.isidentifier()
    ]
    packed.requirements = sorted(requirements)
    packed.left = sorted(f.relative_to(HERE).as_posix() for f in everything if f not in needed)
    packed.size = sum(f.stat().st_size for f in needed)
    packed.whole = sum(f.stat().st_size for f in everything)
    return packed


def _file(module: str) -> Path:
    path = HERE.joinpath(*module.split(".")[1:])
    return path / "__init__.py" if path.is_dir() else path.with_suffix(".py")


def _all_imported(files: set[Path]) -> set[Path]:
    """These files, and all of this package that they import, one through the other."""
    found: set[Path] = set()
    todo = list(files)
    while todo:
        file = todo.pop()
        if file in found:
            continue
        found.add(file)
        # Importing a.b.c runs a and a.b first.
        folder = file.parent
        while folder != HERE.parent:
            todo.append(folder / "__init__.py")
            folder = folder.parent
        for node in _imports(ast.parse(file.read_text(encoding="utf-8"))):
            base = file.parent
            for _ in range(node.level - 1):
                base = base.parent
            stem = base.joinpath(*(node.module or "").split(".")) if node.module else base
            for candidate in (stem, *(stem / alias.name for alias in node.names)):
                if candidate.with_suffix(".py").is_file():
                    todo.append(candidate.with_suffix(".py"))
                elif candidate != base and (candidate / "__init__.py").is_file():
                    todo.append(candidate / "__init__.py")
    return found


def _imports(tree: ast.AST) -> list[ast.ImportFrom]:
    """Imports from this package, but not the packer, nor those for the type checker alone."""
    found: list[ast.ImportFrom] = []
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.If) and getattr(node.test, "id", "") == "TYPE_CHECKING":
            continue
        if isinstance(node, ast.ImportFrom) and node.level and node.module != "pack":
            found.append(node)
        found.extend(_imports(node))
    return found


def main(rig_file: str, folder: str) -> int:
    packed = pack(rig_file, folder)
    sizes = f"{packed.size / 1000:.0f} kB of {packed.whole / 1000:.0f}"
    print(f"{folder}: {len(packed.files)} files, {sizes}")
    print("left ashore: " + (", ".join(packed.left) or "nothing"))
    if packed.requirements:
        print("needs: " + ", ".join(packed.requirements))
    print(f"run it with: {Path(sys.executable).name} {Path(folder) / 'run.py'}")
    return 0
