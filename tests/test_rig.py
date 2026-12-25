"""The rig: parts, wires, and what happens when something goes wrong."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from superinstance.__main__ import main
from superinstance.parts import BUILT_IN, find
from superinstance.rig import REQUIRED, Part, Rig, RigError

EXAMPLES = Path(__file__).parent.parent / "examples" / "rigs"


class Clock:
    """Time that passes when we say so."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def rig(clock):
    return Rig("test", clock=clock, background=False)


def says(rig, id):
    return next(row["says"] for row in rig.status() if row["id"] == id)


def state(rig, id):
    return next(row["state"] for row in rig.status() if row["id"] == id)


class Double(Part):
    inputs = ("value",)
    outputs = ("out",)
    settings = {"times": 2}

    def step(self, value):
        return {"out": value * self.times}


class TestWiring:
    def test_news_goes_all_the_way_in_one_tick(self, rig):
        # Put in backwards on purpose: the wires decide the order.
        rig.add("c", Double)
        rig.add("b", Double, times=3)
        rig.add("a", "value", value=5)
        rig.wire("b.out", "c.value")
        rig.wire("a.out", "b.value")
        rig.tick()
        assert rig.order() == ["a", "b", "c"]
        assert says(rig, "c") == {"out": 30}

    def test_functions_are_parts(self, rig):
        rig.add("a", lambda: 4)
        rig.add("b", lambda x, y=10, *, z: x + y + z, z=100)
        rig.wire("a.out", "b.x")
        rig.tick()
        assert says(rig, "b") == {"out": 114}

    def test_without_news_nothing_runs(self, rig):
        a = rig.add("a", "value", value=1)
        rig.add("b", Double)
        rig.wire("a.out", "b.value")
        for _ in range(5):
            rig.tick()
        assert rig.view()["parts"]["b"]["steps"] == 1
        a.set(7)
        rig.tick()
        assert says(rig, "b") == {"out": 14}

    def test_one_source_for_many_and_many_for_one(self, rig):
        rig.add("a", "value", value=1)
        rig.add("b", "value", value=2)
        rig.add("sum", lambda x, y: x + y)
        rig.wire("a.out", "sum.x")
        rig.wire("b.out", "sum.y")
        rig.add("again", Double)
        rig.wire("a.out", "again.value")
        rig.tick()
        assert (says(rig, "sum"), says(rig, "again")) == ({"out": 3}, {"out": 2})

    def test_it_waits_until_all_it_needs_is_there(self, rig):
        rig.add("a", "value", value=1)
        late = iter([None, None, 5])
        rig.add("b", lambda: next(late, None))
        rig.add("sum", lambda x, y: x + y)
        rig.wire("a.out", "sum.x")
        rig.wire("b.out", "sum.y")
        rig.tick()
        rig.tick()
        assert state(rig, "sum") == "waiting"
        rig.tick()
        assert says(rig, "sum") == {"out": 6}

    @pytest.mark.parametrize(
        "source, target, message",
        [
            ("a.nope", "b.value", "outputs of a are out"),
            ("a.out", "b.nope", "inputs of b are value"),
            ("a", "b.value", "outputs of a are out"),
            ("ghost.out", "b.value", "no part called ghost"),
        ],
    )
    def test_a_wire_to_nowhere(self, rig, source, target, message):
        rig.add("a", "value", value=1)
        rig.add("b", Double)
        with pytest.raises(RigError, match=message):
            rig.wire(source, target)

    def test_an_input_holds_one_wire(self, rig):
        rig.add("a", "value", value=1)
        rig.add("b", Double)
        rig.wire("a.out", "b.value")
        with pytest.raises(RigError, match="taken by a.out -> b.value"):
            rig.wire("a.out", "b.value")

    def test_an_input_with_nothing_on_it(self, rig):
        rig.add("b", Double)
        with pytest.raises(RigError, match="nothing leads to b.value"):
            rig.tick()

    def test_a_ring_is_named_and_the_wire_not_kept(self, rig):
        for id in "abc":
            rig.add(id, Double)
        rig.wire("a.out", "b.value")
        rig.wire("b.out", "c.value")
        with pytest.raises(
            RigError,
            match="a ring: a -> b -> c -> a|a ring: b -> c -> a -> b|a ring: c -> a -> b -> c",
        ):
            rig.wire("c.out", "a.value")
        assert rig.order() == ["a", "b", "c"]
        rig.wire("c.out", "a.value", feedback=True)

    def test_feedback_arrives_one_tick_later(self, rig):
        class Count(Part):
            optional = ("last",)
            outputs = ("out",)
            always = True

            def step(self, last=0):
                return {"out": last + 1}

        rig.add("count", Count)
        rig.wire("count.out", "count.last", feedback=True)
        seen = []
        for _ in range(4):
            rig.tick()
            seen.append(says(rig, "count")["out"])
        assert seen == [1, 2, 3, 4]

    def test_a_long_chain(self, rig):
        n = 3000
        rig.add("p0", "value", value=1)
        for i in range(1, n):
            rig.add(f"p{i}", lambda x: x + 1)
        for i in range(1, n):
            rig._lay(f"p{i - 1}.out", f"p{i}.x", False)
        assert rig.order()[-1] == f"p{n - 1}"


class TestSettings:
    def test_a_setting_nobody_knows(self, rig):
        with pytest.raises(RigError, match="a: no setting called windw .there are: window"):
            rig.add("a", "mean", windw=3)

    def test_a_setting_that_is_missing(self, rig):
        with pytest.raises(RigError, match="value is required"):
            rig.add("a", "value")

    def test_ids(self, rig):
        rig.add("a", "wave")
        for bad in ("a", "", "a.b", "-a", "a b"):
            with pytest.raises(RigError):
                rig.add(bad, "wave")

    def test_a_part_nobody_knows(self, rig):
        with pytest.raises(RigError, match="no part is called 'wav'.*wave"):
            rig.add("a", "wav")
        with pytest.raises(RigError, match="could not be loaded"):
            rig.add("a", "no_such_module:X")
        with pytest.raises(RigError, match="is not a Part"):
            rig.add("a", "json:JSONDecoder")

    def test_keys_come_from_the_environment_and_are_not_saved(self, rig, monkeypatch):
        monkeypatch.setenv("SOME_KEY", "secret")
        part = rig.add(
            "a", "fetch", url="https://example.com", headers={"X-Key": "$SOME_KEY", "Price": "$$5"}
        )
        assert part.headers == {"X-Key": "secret", "Price": "$5"}
        saved = json.dumps(rig.to_dict())
        assert "secret" not in saved and "$SOME_KEY" in saved
        with pytest.raises(RigError, match="environment has no OTHER_KEY"):
            rig.add("b", "value", value="$OTHER_KEY")


class TestTrouble:
    def test_one_fails_and_the_rest_carry_on(self, rig):
        a = rig.add("a", "value", value=0)
        rig.add("bad", lambda x: 1 / x)
        rig.add("good", Double)
        rig.wire("a.out", "bad.x")
        rig.wire("a.out", "good.value")
        rig.tick()
        assert (state(rig, "bad"), state(rig, "good")) == ("failed", "ok")
        assert "ZeroDivisionError" in rig.view()["parts"]["bad"]["error"]
        a.set(2)
        rig.tick()
        assert (state(rig, "bad"), says(rig, "bad")) == ("ok", {"out": 0.5})

    def test_an_output_that_was_not_announced(self, rig):
        class Odd(Part):
            outputs = ("out",)

            def step(self):
                return {"uot": 1}

        rig.add("a", Odd)
        rig.tick()
        assert "uot, which is no output" in rig.view()["parts"]["a"]["error"]

    def test_if_one_cannot_start_the_others_are_closed(self, rig):
        closed = []

        class Door(Part):
            settings = {"stuck": False}

            def start(self):
                if self.stuck:
                    raise OSError("stuck")

            def step(self):
                return None

            def stop(self):
                closed.append(self)

        first = rig.add("a", Door)
        rig.add("b", Door, stuck=True)
        with pytest.raises(RigError, match="b did not start: OSError: stuck"):
            rig.start()
        assert closed == [first]

    def test_stopping_goes_on_past_a_part_that_will_not(self, rig):
        closed = []

        class Door(Part):
            settings = {"name": REQUIRED}

            def step(self):
                return None

            def stop(self):
                closed.append(self.name)
                if self.name == "b":
                    raise OSError("jammed")

        for name in "abc":
            rig.add(name, Door, name=name)
        with rig:
            rig.tick()
        assert closed == ["c", "b", "a"]
        assert "while stopping" in rig.view()["parts"]["b"]["error"]

    def test_a_part_that_went_quiet(self, rig, clock):
        words = iter([1, 2])
        rig.add("a", lambda: next(words, None), quiet_after=5)
        rig.tick()
        clock.now += 4
        rig.tick()
        assert state(rig, "a") == "ok"
        clock.now += 6
        rig.tick()
        assert state(rig, "a") == "quiet"


class TestTime:
    def test_every(self, rig, clock):
        rig.add("a", lambda: 1, every=1.0)
        rig.run(seconds=10, hz=10, sleep=clock.sleep)
        assert rig.ticks in (100, 101)
        assert rig.view()["parts"]["a"]["steps"] == 10

    def test_a_slow_part_holds_nobody_up(self):
        rig = Rig()
        gate = threading.Event()

        class Slow(Part):
            inputs = ("value",)
            outputs = ("out",)
            background = True

            def step(self, value):
                gate.wait(5)
                return {"out": value}

        count = iter(range(1, 1000))
        rig.add("fast", lambda: next(count))
        rig.add("slow", Slow)
        rig.wire("fast.out", "slow.value")
        for _ in range(5):
            rig.tick()
        assert (says(rig, "fast"), state(rig, "slow")) == ({"out": 5}, "working")
        gate.set()
        rig._places["slow"].job.join()
        rig.tick()
        rig._places["slow"].job.join()
        rig.stop()
        # The first it was given, then the latest; what came between is passed over.
        assert [says(rig, "slow"), rig.view()["parts"]["slow"]["steps"]] == [{"out": 6}, 2]

    def test_a_background_part_that_fails(self):
        rig = Rig()

        class Bad(Part):
            background = True

            def step(self):
                raise OSError("away")

        rig.add("bad", Bad)
        rig.tick()
        rig._places["bad"].job.join()
        rig.stop()
        assert state(rig, "bad") == "failed"

    def test_history(self, rig, clock):
        rig.add("w", "wave", low=0, high=10, period=4)
        rig.add("m", "mean", window=1)
        rig.wire("w.out", "m.value")
        for _ in range(3):
            rig.tick()
            clock.now += 1
        assert [(t, round(v, 6)) for t, v in rig.history("w.out")] == [
            (1000, 0),
            (1001, 5),
            (1002, 10),
        ]


class TestWhileItRuns:
    def test_parts_come_and_go(self, rig):
        rig.add("a", "value", value=3)
        rig.tick()
        rig.add("b", Double)
        rig.wire("a.out", "b.value")
        rig.part("a").set(4)
        rig.tick()
        assert says(rig, "b") == {"out": 8}
        rig.remove("a")
        assert len(rig) == 1 and rig.loose_ends() == ["b.value"]
        rig.add("a", "value", value=5)
        rig.wire("a.out", "b.value")
        rig.tick()
        assert says(rig, "b") == {"out": 10}


class TestFiles:
    def test_there_and_back(self, rig, tmp_path):
        rig.add("w", "wave", every=0.5, high=3)
        rig.add("m", "mean", quiet_after=9)
        rig.wire("w.out", "m.value")
        rig.save(tmp_path / "r.json")
        again = Rig.load(tmp_path / "r.json")
        assert again.to_dict() == rig.to_dict()

    def test_a_function_has_no_name_to_save(self, rig):
        rig.add("f", lambda: 1)
        with pytest.raises(RigError, match="f is a function"):
            rig.to_dict()

    @pytest.mark.parametrize(
        "data, message",
        [
            ({}, "not a rig"),
            ({"rig": 2}, "not a rig"),
            ({"rig": 1, "prats": {}}, "prats"),
            ({"rig": 1, "parts": {"a": {"part": "wave", "setings": {}}}}, "setings"),
            ({"rig": 1, "parts": {"a": {}}}, "which part"),
            ({"rig": 1, "parts": {"a": "wave"}}, "names and values"),
            (
                {"rig": 1, "parts": {"a": {"part": "wave", "settings": {"every": 3}}}},
                "beside settings",
            ),
            ({"rig": 1, "wires": [{"from": "a.b"}]}, "from and to"),
            (
                {
                    "rig": 1,
                    "parts": {"a": {"part": "mean"}, "b": {"part": "mean"}},
                    "wires": [
                        {"from": "a.out", "to": "b.value"},
                        {"from": "b.out", "to": "a.value"},
                    ],
                },
                "a ring",
            ),
        ],
    )
    def test_mistakes_in_a_file(self, data, message):
        with pytest.raises(RigError, match=message):
            Rig.from_dict(data)


class TestLight:
    """Nothing is loaded that was not asked for."""

    def loaded(self, code):
        script = f"import sys\n{code}\nprint(' '.join(sorted(m for m in sys.modules)))"
        out = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, check=True
        )
        return set(out.stdout.split())

    def test_a_rig_of_numbers_knows_no_web_and_no_agents(self):
        there = self.loaded("from superinstance import Rig; r = Rig(); r.add('m', 'mean')")
        ours = {m for m in there if m.startswith("superinstance")}
        assert ours == {
            "superinstance",
            "superinstance.exceptions",
            "superinstance.rig",
            "superinstance.parts",
            "superinstance.parts.signal",
        }
        assert "urllib.request" not in there

    def test_every_name_in_the_shop_window_can_be_had(self):
        import superinstance

        for name in superinstance.__all__:
            assert getattr(superinstance, name) is not None
        with pytest.raises(AttributeError):
            _ = superinstance.nothing


class TestCommands:
    def test_every_part_is_in_order(self, capsys):
        for name in BUILT_IN:
            part = find(name)
            assert part.__doc__, name
            assert main(["parts", name]) == 0
        assert main(["parts"]) == 0
        assert "threshold" in capsys.readouterr().out

    def test_check_and_a_mistake(self, tmp_path, capsys):
        assert main(["check", str(EXAMPLES / "greenhouse.json")]) == 0
        assert "ready to sail" in capsys.readouterr().out
        (tmp_path / "r.json").write_text('{"rig": 1, "parts": {"m": {"part": "mean"}}}')
        assert main(["check", str(tmp_path / "r.json")]) == 2
        assert "nothing leads to m.value" in capsys.readouterr().err

    def test_run_tells_by_its_exit_code(self, tmp_path):
        path = tmp_path / "r.json"
        path.write_text('{"rig": 1, "parts": {"w": {"part": "wave"}}}')
        assert main(["run", str(path), "--seconds", "0.05", "--hz", "50"]) == 0
        path.write_text(
            '{"rig": 1, "parts": {"w": {"part": "fetch", "settings": {"url": "http://127.0.0.1:9"}}}}'
        )
        assert main(["run", str(path), "--seconds", "0.05", "--hz", "50"]) == 1


class TestPack:
    def packed(self, rig_file, tmp_path):
        assert main(["pack", str(rig_file), str(tmp_path / "app")]) == 0
        app = tmp_path / "app"
        return app, {f.relative_to(app).as_posix() for f in app.rglob("*") if f.is_file()}

    def sail(self, app, *args):
        # -I and a bare environment: this package cannot be found from here.
        env = {k: v for k, v in os.environ.items() if k in ("SYSTEMROOT", "PATH", "TEMP")}
        code = (
            "import sys, runpy; sys.path = [p for p in sys.path if 'site-packages' not in p];"
            "sys.meta_path = [f for f in sys.meta_path if 'editable' not in repr(f).lower()];"
            "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"
        )
        return subprocess.run(
            [sys.executable, "-I", "-c", code, str(app / "run.py"), *args],
            capture_output=True,
            text=True,
            cwd=app,
            env=env,
            timeout=60,
        )

    def test_a_puppet_needs_little(self, tmp_path):
        app, files = self.packed(EXAMPLES / "puppet.json", tmp_path)
        ours = {f.removeprefix("superinstance/") for f in files if f.startswith("superinstance/")}
        assert ours == {
            "__init__.py",
            "__main__.py",
            "exceptions.py",
            "rig.py",
            "parts/__init__.py",
            "parts/signal.py",
            "parts/midi.py",
        }
        out = self.sail(app, "--seconds", "0.3")
        assert out.returncode == 0, out.stderr
        assert (app / "puppet.mid").read_bytes()[:4] == b"MThd"

    def test_a_part_of_your_own_comes_along(self, tmp_path):
        app, files = self.packed(EXAMPLES / "greenhouse.json", tmp_path)
        assert "room.py" in files and "superinstance/models.py" not in files
        out = self.sail(app, "--seconds", "0.3")
        assert out.returncode == 0, out.stderr
        assert "room" in out.stdout

    def test_growing_brings_in_what_is_new_and_nothing_else(self, tmp_path):
        small = tmp_path / "r.json"
        small.write_text('{"rig": 1, "parts": {"v": {"part": "value", "settings": {"value": 1}}}}')
        _, before = self.packed(small, tmp_path)
        small.write_text(
            json.dumps(
                {
                    "rig": 1,
                    "parts": {
                        "v": {"part": "value", "settings": {"value": 1}},
                        "m": {"part": "model"},
                    },
                    "wires": [{"from": "v.out", "to": "m.value"}],
                }
            )
        )
        _, after = self.packed(small, tmp_path)
        assert after - before == {
            "superinstance/parts/think.py",
            "superinstance/models.py",
            "superinstance/_net.py",
        }
        assert before <= after

    def test_it_does_not_write_into_a_folder_of_something_else(self, tmp_path):
        (tmp_path / "app").mkdir()
        (tmp_path / "app" / "thesis.txt").write_text("years of work")
        assert main(["pack", str(EXAMPLES / "puppet.json"), str(tmp_path / "app")]) == 2
        assert [f.name for f in (tmp_path / "app").iterdir()] == ["thesis.txt"]


class TestExamples:
    def test_the_greenhouse_gets_warm_and_stays_there(self, clock, tmp_path, monkeypatch):
        monkeypatch.syspath_prepend(str(EXAMPLES))
        monkeypatch.chdir(tmp_path)
        rig = Rig.load(EXAMPLES / "greenhouse.json", clock=clock)
        temps = []
        rig.run(
            seconds=1800,
            hz=2,
            sleep=clock.sleep,
            after_tick=lambda r: temps.append(says(r, "room")["temp_C"]),
        )
        assert max(temps) < 22.5
        assert all(abs(t - 21) < 0.3 for t in temps[-600:])
        assert set(says(rig, "cold")) == {"crossed", "back"}  # it was cold, and then it was not
        assert len((tmp_path / "greenhouse.jsonl").read_text().splitlines()) == 180
        assert all(row["state"] == "ok" for row in rig.status())

    def test_every_example_is_checked_somewhere(self):
        assert {f.stem for f in EXAMPLES.glob("*.json")} == {"greenhouse", "puppet", "press"}
