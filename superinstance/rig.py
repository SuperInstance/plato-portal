"""Rig: connect small parts into an application.

A ship carries the sails the voyage needs and leaves the others ashore. A rig
is a set of *parts* and the *wires* between them, and nothing that was not
asked for is loaded.

    rig = Rig("greenhouse")
    rig.add("probe", "wave", low=18, high=26, period=60)
    rig.add("smooth", "mean", window=5)
    rig.add("alarm", "threshold", above=24, back=23)
    rig.wire("probe.out", "smooth.value")
    rig.wire("smooth.out", "alarm.value")
    rig.run(seconds=60, hz=2)

This file is the whole engine. It uses the standard library and imports no
part by itself.

How a tick goes: parts run in an order in which news flows forward. A part
without inputs runs every tick, or every ``every`` seconds. A part with inputs
runs when one of them has something new and all it must have have arrived. A
part that raises is marked failed, and the rest carry on. Parts that wait for
others, such as a web page or a model, work in the background: their answer
comes in with a later tick, and nobody stands still for it.
"""

from __future__ import annotations

import inspect
import json
import os
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from .exceptions import SuperInstanceError

FORMAT = 1
HISTORY = 256
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


class RigError(SuperInstanceError):
    """A rig that cannot sail: a wire to nowhere, a ring, a missing setting."""


class _Required:
    def __repr__(self) -> str:
        return "(required)"


#: The default of a setting that has none.
REQUIRED: Any = _Required()


class Part:
    """One piece of work with a fixed set of openings.

    Subclass it, say what goes in, what comes out and what can be set, and
    write ``step``::

        class Double(Part):
            inputs = ("value",)
            outputs = ("out",)
            settings = {"times": 2}

            def step(self, value):
                return {"out": value * self.times}

    ``step`` returns a dictionary of outputs, or None for "nothing new". A
    setting may be ``REQUIRED``. Third-party packages a part imports belong
    in ``needs``, and are imported in ``start``.
    """

    inputs: ClassVar[tuple[str, ...]] = ()
    #: Inputs the part can run without.
    optional: ClassVar[tuple[str, ...]] = ()
    outputs: ClassVar[tuple[str, ...]] = ()
    settings: ClassVar[Mapping[str, Any]] = {}
    needs: ClassVar[tuple[str, ...]] = ()
    #: Step on every tick, with or without news.
    always: ClassVar[bool] = False
    #: Hand over only the inputs that are new, not the latest of each.
    fresh: ClassVar[bool] = False
    #: Step in a thread, because it may take long. While it does, news waits,
    #: and the latest is what the next step gets.
    background: ClassVar[bool] = False

    #: Seconds, from the rig's clock. Use this and not time.time(), so that a
    #: rig can be run faster than life.
    now: float = 0.0

    def __init__(self, **given: Any) -> None:
        unknown = sorted(set(given) - set(self.settings))
        if unknown:
            known = ", ".join(self.settings) or "none"
            raise RigError(f"no setting called {', '.join(unknown)} (there are: {known})")
        for name, default in self.settings.items():
            value = given.get(name, default)
            if value is REQUIRED:
                raise RigError(f"the setting {name} is required")
            setattr(self, name, value)
        self.setup()

    def setup(self) -> None:
        """Check the settings; make the first state."""

    def start(self) -> None:
        """Open what needs opening. Called once, before the first step."""

    if TYPE_CHECKING:
        # Each part has inputs and settings of its own, which only it knows.
        step: Callable[..., Mapping[str, Any] | None]

        def __getattr__(self, name: str) -> Any: ...

    else:

        def step(self, **inputs):
            raise NotImplementedError

    def stop(self) -> None:
        """Close it again. Called even when another part failed."""


class _Function(Part):
    """A plain function as a part: its arguments go in, its result is ``out``."""

    outputs = ("out",)

    def __init__(self, function: Callable[..., Any], given: Mapping[str, Any]) -> None:
        self._function, self._given = function, dict(given)
        needed: list[str] = []
        optional: list[str] = []
        for p in inspect.signature(function).parameters.values():
            if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD, p.POSITIONAL_ONLY):
                raise RigError(f"{p} has no name to wire to")
            if p.name not in given:
                (needed if p.default is p.empty else optional).append(p.name)
        self.inputs, self.optional = tuple(needed), tuple(optional)  # type: ignore[misc]

    def step(self, **inputs: Any) -> Mapping[str, Any] | None:
        result = self._function(**self._given, **inputs)
        return None if result is None else {"out": result}


@dataclass
class _Wire:
    """An edge, with the latest value on it and what went before."""

    source: str
    output: str
    target: str
    input: str
    feedback: bool = False
    value: Any = None
    count: int = 0  # values so far
    seen: int = 0  # values the target has taken
    at: float | None = None
    waiting: list[Any] = field(default_factory=list)
    history: deque[tuple[float, Any]] = field(default_factory=lambda: deque(maxlen=HISTORY))

    def put(self, value: Any, now: float) -> None:
        self.value, self.at = value, now
        self.count += 1
        self.history.append((now, value))

    def __str__(self) -> str:
        return f"{self.source}.{self.output} -> {self.target}.{self.input}"


class _Job(threading.Thread):
    """One step in the background."""

    def __init__(self, part: Part, inputs: dict[str, Any]) -> None:
        super().__init__(daemon=True)
        self._part, self._inputs = part, inputs
        self.said: Mapping[str, Any] | None = None
        self.error: Exception | None = None
        self.took = 0.0

    def run(self) -> None:
        began = time.perf_counter()
        try:
            self.said = self._part.step(**self._inputs)
        except Exception as error:
            self.error = error
        self.took = time.perf_counter() - began


@dataclass
class _Place:
    """A part where it stands in the rig."""

    part: Part
    kind: str | None  # how to find it again; None for a function
    given: dict[str, Any]
    every: float | None = None
    quiet_after: float | None = None
    due: float | None = None
    steps: int = 0
    failures: int = 0
    error: str | None = None
    seconds: float = 0.0  # spent in step, altogether
    spoke: float | None = None
    began: float | None = None
    outputs: dict[str, Any] = field(default_factory=dict)
    job: _Job | None = None


class Rig:
    """Parts, and the wires between them."""

    def __init__(
        self,
        name: str = "rig",
        clock: Callable[[], float] = time.time,
        background: bool = True,
    ) -> None:
        self.name = name
        #: False makes every part finish within its tick, as a test wants it.
        self.background = background
        self.ticks = 0
        self._clock = clock
        self._places: dict[str, _Place] = {}
        self._wires: list[_Wire] = []
        # The same wires by the part they lead to, and by the part they leave.
        self._into: dict[str, list[_Wire]] = {}
        self._out_of: dict[str, list[_Wire]] = {}
        self._order: list[str] | None = None
        self._running = False

    # ---- putting it together ----

    def add(
        self,
        id: str,
        part: str | Part | type[Part] | Callable[..., Any],
        *,
        every: float | None = None,
        quiet_after: float | None = None,
        **settings: Any,
    ) -> Part:
        """Put a part in place.

        ``part`` is a name from ``superinstance parts``, ``"module:Class"``
        for one of your own, a Part, or any function. ``every`` is the least
        number of seconds between two steps. After ``quiet_after`` seconds
        without a word the part is reported as quiet.

        A setting of the form ``"$NAME"`` is read from the environment, and
        stays ``"$NAME"`` when the rig is saved. Keep keys that way.
        """
        if not _ID.fullmatch(id):
            raise RigError(f"{id!r}: use letters, digits, - and _ for an id")
        if id in self._places:
            raise RigError(f"there is a part called {id} already")
        kind: str | None = None
        try:
            if isinstance(part, str):
                from .parts import find

                kind, part = part, find(part)
            if isinstance(part, type) and issubclass(part, Part):
                kind = kind or f"{part.__module__}:{part.__qualname__}"
                made = part(**{k: _from_environment(v) for k, v in settings.items()})
            elif isinstance(part, Part):
                if settings:
                    raise RigError("this part is made already, so it takes no settings")
                made = part
            elif callable(part):
                made = _Function(part, settings)
            else:
                raise RigError(f"{part!r} is not a part")
        except RigError as error:
            raise RigError(f"{id}: {error}") from None
        if every is not None and every <= 0:
            raise RigError(f"{id}: every must be more than 0 seconds")
        self._places[id] = _Place(made, kind, settings, every, quiet_after)
        self._into[id], self._out_of[id] = [], []
        self._order = None
        if self._running:
            self._start(id)
        return made

    def wire(self, source: str, target: str, *, feedback: bool = False) -> None:
        """Lead an output to an input: ``rig.wire("probe.out", "mean.value")``.

        ``feedback=True`` closes a loop on purpose. What it carries arrives
        one tick later.
        """
        wire = self._lay(source, target, feedback)
        try:
            self.order()
        except RigError:
            self._take_up(wire)
            raise

    def _lay(self, source: str, target: str, feedback: bool) -> _Wire:
        a, output = self._end(source, "outputs")
        b, input_ = self._end(target, "inputs")
        for wire in self._into[b]:
            if wire.input == input_:
                raise RigError(f"{target} is taken by {wire}; one input holds one wire")
        wire = _Wire(a, output, b, input_, feedback)
        self._wires.append(wire)
        self._into[b].append(wire)
        self._out_of[a].append(wire)
        self._order = None
        return wire

    def _take_up(self, wire: _Wire) -> None:
        # By identity: two wires can look the same.
        self._wires = [w for w in self._wires if w is not wire]
        self._into[wire.target] = [w for w in self._into[wire.target] if w is not wire]
        self._out_of[wire.source] = [w for w in self._out_of[wire.source] if w is not wire]
        self._order = None

    def remove(self, id: str) -> None:
        """Take a part out, and its wires with it. The rig can go on running."""
        place = self._place(id)
        if self._running:
            place.part.stop()
        for wire in (*self._into[id], *self._out_of[id]):
            self._take_up(wire)
        del self._places[id], self._into[id], self._out_of[id]
        self._order = None

    def part(self, id: str) -> Part:
        return self._place(id).part

    def _place(self, id: str) -> _Place:
        try:
            return self._places[id]
        except KeyError:
            there = ", ".join(self._places) or "none"
            raise RigError(f"there is no part called {id} (there are: {there})") from None

    def _end(self, end: str, side: str) -> tuple[str, str]:
        id, dot, port = end.partition(".")
        part = self._place(id).part
        ports = part.outputs if side == "outputs" else (*part.inputs, *part.optional)
        if not dot or port not in ports:
            raise RigError(f"{end!r}: the {side} of {id} are {', '.join(ports) or 'none'}")
        return id, port

    def order(self) -> list[str]:
        """The parts in the order they run. A ring without feedback is an error."""
        if self._order is not None:
            return self._order
        before: dict[str, set[str]] = {id: set() for id in self._places}
        after: dict[str, list[str]] = {id: [] for id in self._places}
        for w in self._wires:
            if not w.feedback and w.source not in before[w.target]:
                before[w.target].add(w.source)
                after[w.source].append(w.target)
        left = {id: len(s) for id, s in before.items()}
        ready = deque(id for id in self._places if not left[id])
        order = []
        while ready:
            id = ready.popleft()
            order.append(id)
            for next_ in after[id]:
                left[next_] -= 1
                if not left[next_]:
                    ready.append(next_)
        if len(order) < len(self._places):
            # Walk back from any part that never got ready; the walk must
            # come round to a part it has met.
            stuck = {id for id in self._places if left[id]}
            walk = [min(stuck)]
            while True:
                previous = min(before[walk[-1]] & stuck)
                if previous in walk:
                    ring = [previous, *reversed(walk[walk.index(previous) :])]
                    break
                walk.append(previous)
            raise RigError(
                f"a ring: {' -> '.join(ring)}. If it is meant, give one of its wires feedback=True"
            )
        self._order = order
        return order

    def loose_ends(self) -> list[str]:
        """Inputs a part cannot run without and that nothing leads to."""
        wired = {(w.target, w.input) for w in self._wires}
        return [
            f"{id}.{port}"
            for id, place in self._places.items()
            for port in place.part.inputs
            if (id, port) not in wired
        ]

    # ---- sailing ----

    def start(self) -> None:
        """Start every part. If one cannot, stop those that did and raise."""
        if self._running:
            return
        loose = self.loose_ends()
        if loose:
            raise RigError(f"nothing leads to {', '.join(loose)}")
        started: list[str] = []
        for id in self.order():
            try:
                self._start(id)
            except Exception as error:
                for done in reversed(started):
                    self._quietly_stop(done)
                raise RigError(f"{id} did not start: {_say(error)}") from error
            started.append(id)
        self._running = True

    def _start(self, id: str) -> None:
        place = self._places[id]
        place.part.now = place.began = self._clock()
        place.part.start()

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        for id in reversed(self.order()):
            self._quietly_stop(id)

    def _quietly_stop(self, id: str) -> None:
        place = self._places[id]
        if place.job:
            # Let it finish if it is about to; a request that hangs is left.
            place.job.join(timeout=5)
            self._collect(id, place.job, self._clock())
        try:
            place.part.stop()
        except Exception as error:
            place.failures += 1
            place.error = f"while stopping: {_say(error)}"

    def __enter__(self) -> Rig:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()

    def tick(self) -> None:
        """One pass over the parts."""
        self.start()
        now = self._clock()
        for w in self._wires:
            if w.waiting:
                w.put(w.waiting.pop(), now)
                w.waiting.clear()
        for id in self.order():
            self._step(id, now)
        self.ticks += 1

    def _step(self, id: str, now: float) -> None:
        place = self._places[id]
        part = place.part
        if place.job:
            if place.job.is_alive():
                return
            self._collect(id, place.job, now)
        leading = self._into[id]
        if place.due is not None and now < place.due:
            return
        if not part.always and (part.inputs or part.optional):
            if not any(w.count > w.seen for w in leading):
                return
            arrived = {w.input for w in leading if w.count}
            if not arrived.issuperset(part.inputs):
                return
        if part.fresh:
            inputs = {w.input: w.value for w in leading if w.count > w.seen}
        else:
            inputs = {w.input: w.value for w in leading if w.count}
        for w in leading:
            w.seen = w.count
        if place.every is not None:
            # Keep to the beat, unless a beat was missed.
            beat = (place.due if place.due is not None else now) + place.every
            place.due = beat if beat > now else now + place.every
        part.now = now
        place.steps += 1
        job = _Job(part, inputs)
        if part.background and self.background:
            place.job = job
            job.start()
        else:
            job.run()
            self._collect(id, job, now)

    def _collect(self, id: str, job: _Job, now: float) -> None:
        """Take in what a step said, and pass it on."""
        place = self._places[id]
        place.job = None
        if job.ident is not None and job.is_alive():
            return
        place.seconds += job.took
        error, said = job.error, job.said
        if error is None and said:
            strange = set(said) - set(place.part.outputs)
            if strange:
                error = RigError(f"step gave {', '.join(sorted(strange))}, which is no output")
        if error is not None:
            place.failures += 1
            place.error = _say(error)
            return
        place.error = None
        if not said:
            return
        place.spoke = now
        place.outputs.update(said)
        for w in self._out_of[id]:
            if w.output in said:
                if w.feedback:
                    w.waiting[:] = [said[w.output]]
                else:
                    w.put(said[w.output], now)

    def run(
        self,
        *,
        seconds: float | None = None,
        hz: float = 10.0,
        after_tick: Callable[[Rig], Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> Rig:
        """Tick at ``hz`` for ``seconds``, or until interrupted; then stop."""
        if hz <= 0:
            raise RigError("hz must be more than 0")
        with self:
            begin = next_ = self._clock()
            while seconds is None or next_ < begin + seconds:
                self.tick()
                if after_tick:
                    after_tick(self)
                next_ = max(next_ + 1 / hz, self._clock())
                sleep(max(0.0, next_ - self._clock()))
        return self

    # ---- looking at it ----

    def status(self) -> list[dict[str, Any]]:
        """One row for each part: what a person wants to know at a glance."""
        now = self._clock()
        rows = []
        for id in self.order():
            place = self._places[id]
            last = place.spoke if place.spoke is not None else place.began
            if place.error:
                state = "failed"
            elif place.job and place.job.is_alive():
                state = "working"
            elif not place.steps:
                state = "waiting"
            elif place.quiet_after and last is not None and now - last > place.quiet_after:
                state = "quiet"
            else:
                state = "ok"
            rows.append(
                {"id": id, "state": state, "says": dict(place.outputs), "error": place.error}
            )
        return rows

    def view(self) -> dict[str, Any]:
        """Everything, for whoever has to find out why."""
        return {
            "name": self.name,
            "ticks": self.ticks,
            "order": list(self.order()),
            "parts": {
                id: {
                    "part": p.kind,
                    "steps": p.steps,
                    "failures": p.failures,
                    "error": p.error,
                    "ms_each": round(1000 * p.seconds / p.steps, 3) if p.steps else None,
                }
                for id, p in self._places.items()
            },
            "wires": [
                {
                    "wire": str(w),
                    "feedback": w.feedback,
                    "count": w.count,
                    "value": w.value,
                    "at": w.at,
                }
                for w in self._wires
            ],
        }

    def history(self, wire_from: str) -> list[tuple[float, Any]]:
        """The last values an output sent down a wire, as (time, value)."""
        id, port = self._end(wire_from, "outputs")
        for w in self._out_of[id]:
            if w.output == port:
                return list(w.history)
        raise RigError(f"no wire leaves {wire_from}")

    # ---- keeping it ----

    def to_dict(self) -> dict[str, Any]:
        parts = {}
        for id, place in self._places.items():
            if place.kind is None:
                raise RigError(f"{id} is a function or a ready-made part, and has no name to save")
            entry: dict[str, Any] = {"part": place.kind}
            if place.given:
                entry["settings"] = place.given
            for name in ("every", "quiet_after"):
                if getattr(place, name) is not None:
                    entry[name] = getattr(place, name)
            parts[id] = entry
        wires = [
            {"from": f"{w.source}.{w.output}", "to": f"{w.target}.{w.input}"}
            | ({"feedback": True} if w.feedback else {})
            for w in self._wires
        ]
        return {"rig": FORMAT, "name": self.name, "parts": parts, "wires": wires}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], **kwargs: Any) -> Rig:
        """Build a rig from its description.

        A rig file names code to run, so read one from a stranger the way you
        would read a script.
        """
        if not isinstance(data, Mapping) or data.get("rig") != FORMAT:
            raise RigError(f'not a rig: it should say "rig": {FORMAT}')
        _only(data, {"rig", "name", "about", "parts", "wires"}, "the rig")
        rig = cls(str(data.get("name", "rig")), **kwargs)
        for id, entry in data.get("parts", {}).items():
            _only(entry, {"part", "settings", "every", "quiet_after"}, id)
            if "part" not in entry:
                raise RigError(f"{id} does not say which part it is")
            settings = entry.get("settings", {})
            clash = {"every", "quiet_after", "id", "part"} & set(settings)
            if clash:
                raise RigError(f"{id}: {', '.join(sorted(clash))} goes beside settings, not in it")
            rig.add(
                id,
                entry["part"],
                every=entry.get("every"),
                quiet_after=entry.get("quiet_after"),
                **settings,
            )
        for wire in data.get("wires", []):
            _only(wire, {"from", "to", "feedback"}, "a wire")
            if "from" not in wire or "to" not in wire:
                raise RigError(f"a wire needs from and to: {dict(wire)}")
            rig._lay(wire["from"], wire["to"], bool(wire.get("feedback", False)))
        rig.order()  # once for all of them: is there a ring?
        return rig

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def read(path: str | Path) -> dict[str, Any]:
        """A rig file as it stands, without loading its parts."""
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except ValueError as error:
            raise RigError(f"{path} is not JSON: {error}") from None
        if not isinstance(data, dict) or data.get("rig") != FORMAT:
            raise RigError(f'{path} is not a rig: it should say "rig": {FORMAT}')
        return data

    @classmethod
    def load(cls, path: str | Path, **kwargs: Any) -> Rig:
        return cls.from_dict(cls.read(path), **kwargs)

    def __len__(self) -> int:
        return len(self._places)

    def __repr__(self) -> str:
        return f"Rig({self.name!r}, {len(self._places)} parts, {len(self._wires)} wires)"


def _only(entry: Any, known: Iterable[str], what: str) -> None:
    """A misspelled word in a file should not be passed over in silence."""
    if not isinstance(entry, Mapping):
        raise RigError(f"{what} should be a set of names and values, not {entry!r}")
    strange = sorted(set(entry) - set(known))
    if strange:
        raise RigError(f"{what} says {', '.join(strange)}, which means nothing here")


def _from_environment(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _from_environment(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_from_environment(v) for v in value]
    if isinstance(value, str) and value.startswith("$$"):
        return value[1:]
    if isinstance(value, str) and re.fullmatch(r"\$[A-Za-z_][A-Za-z0-9_]*", value):
        try:
            return os.environ[value[1:]]
        except KeyError:
            raise RigError(f"the environment has no {value[1:]}") from None
    return value


def _say(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
