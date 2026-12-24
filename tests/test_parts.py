"""The parts in the locker, one by one."""

import json

import pytest

from superinstance.__main__ import main
from superinstance.rig import Rig, RigError

from .test_models import Server
from .test_rig import EXAMPLES, Clock, says, state


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def rig(clock):
    return Rig("test", clock=clock, background=False)


@pytest.fixture
def server():
    s = Server()
    yield s
    s.http.shutdown()
    s.http.server_close()


def feed(rig, clock, id, port, values):
    """Give one input a row of values; collect what the part says to each."""
    row = iter(values)
    rig.add("feed", lambda: next(row, None))
    rig.wire("feed.out", f"{id}.{port}")
    heard = []
    part = rig.part(id)
    step = part.step
    part.step = lambda **kw: heard.append(step(**kw)) or heard[-1]
    for _ in values:
        rig.tick()
        clock.now += 1
    return heard


def test_mean(rig, clock):
    rig.add("m", "mean", window=3)
    assert [r["out"] for r in feed(rig, clock, "m", "value", [3, 6, 9, 12])] == [3, 4.5, 6, 9]
    with pytest.raises(RigError):
        rig.add("x", "mean", window=0)


def test_threshold_rings_once(rig, clock):
    rig.add("t", "threshold", above=10, back=8)
    heard = feed(rig, clock, "t", "value", [9, 11, 9, 11, 8, 11])
    assert heard == [None, {"crossed": 11}, None, None, {"back": 8}, {"crossed": 11}]


def test_threshold_downwards(rig, clock):
    rig.add("t", "threshold", below=0)
    assert feed(rig, clock, "t", "value", [1, -1, -2, 0]) == [
        None,
        {"crossed": -1},
        None,
        {"back": 0},
    ]


@pytest.mark.parametrize(
    "settings", [{}, {"above": 1, "below": 0}, {"above": 1, "back": 2}, {"below": 1, "back": 0}]
)
def test_threshold_settings_that_make_no_sense(rig, settings):
    with pytest.raises(RigError):
        rig.add("t", "threshold", **settings)


def test_pid_does_not_wind_up(rig, clock):
    rig.add("p", "pid", kp=0.1, ki=0.1, low=0, high=1)
    rig.add("goal", "value", value=10.0)
    rig.wire("goal.out", "p.target")
    # Far off for a long time, then there. A controller that had gone on
    # adding up would still push at full strength.
    heard = [r["out"] for r in feed(rig, clock, "p", "value", [0.0] * 100 + [11.0] * 10)]
    assert heard[50] == 1.0
    assert heard[-1] == 0.0


def test_fetch_and_pick(rig, server):
    server.script = [(200, {}, {"items": [{"title": "Tide turns"}]})]
    rig.add("f", "fetch", url=server.url, pick="items.0.title", every=60)
    rig.tick()
    rig.tick()
    assert says(rig, "f") == {"out": "Tide turns"}
    assert len(server.requests) == 1


def test_fetch_when_the_way_ends(rig, server):
    server.script = [(200, {}, {"items": []})]
    rig.add("f", "fetch", url=server.url, pick="items.0.title")
    rig.tick()
    assert state(rig, "f") == "failed"
    assert "no '0' on the way to 'items.0.title'" in rig.view()["parts"]["f"]["error"]


def test_fetch_says_what_is_missing(rig):
    with pytest.raises(RigError, match="not an http address"):
        rig.add("f", "fetch", url="file:///etc/passwd")


def test_send(rig, server):
    rig.add("v", "value", value="hello")
    rig.add("s", "send", url=server.url + "/hook", key="text")
    rig.wire("v.out", "s.value")
    rig.tick()
    path, headers, body = server.requests[0]
    assert (path, body, headers["Content-Type"]) == (
        "/v1/hook",
        {"text": "hello"},
        "application/json",
    )


def test_send_passes_on_the_answer(rig, server):
    server.script = [(200, {}, {"room": {"state": "calm"}}), (200, {}, b"ok")]
    ask = rig.add("v", "value", value=["hi"])
    rig.add("s", "send", url=server.url, key="messages", extra={"schema": 1}, pick="room.state")
    rig.wire("v.out", "s.value")
    rig.tick()
    assert says(rig, "s") == {"out": "calm"}
    assert server.requests[0][2] == {"schema": 1, "messages": ["hi"]}
    ask.set(["again"])
    rig.tick()
    assert "not JSON" in rig.view()["parts"]["s"]["error"]


def test_send_follows_nobody(rig, server):
    server.script = [(302, {"Location": "http://127.0.0.1:9/"}, {})]
    rig.add("v", "value", value="hello")
    rig.add("s", "send", url=server.url)
    rig.wire("v.out", "s.value")
    rig.tick()
    assert "it moved to" in rig.view()["parts"]["s"]["error"]


def test_log(rig, clock, tmp_path):
    rig.add("l", "log", path=str(tmp_path / "deep" / "log.jsonl"))
    feed(rig, clock, "l", "value", [1, {"é": 2}])
    rig.stop()
    lines = [
        json.loads(line)
        for line in (tmp_path / "deep" / "log.jsonl").read_text("utf-8").splitlines()
    ]
    assert lines == [{"at": 1000.0, "value": 1}, {"at": 1001.0, "value": {"é": 2}}]


def test_model(rig, server, monkeypatch):
    monkeypatch.setenv("SUPERINSTANCE_MODEL", "m")
    monkeypatch.setenv("SUPERINSTANCE_BASE_URL", server.url)
    rig.add("v", "value", value="{braces} are fine")
    rig.add("m", "model", prompt="About {value}:", system="Be brief.")
    rig.wire("v.out", "m.value")
    rig.tick()
    assert says(rig, "m") == {"out": "hello"}
    assert server.requests[0][2]["messages"] == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "About {braces} are fine:"},
    ]


def test_model_without_a_model(rig):
    rig.add("v", "value", value=1)
    rig.add("m", "model")
    rig.wire("v.out", "m.value")
    with pytest.raises(RigError, match="m did not start.*no model is set"):
        rig.tick()


def test_agent_remembers_once_and_answers(rig, tmp_path):
    fact = rig.add("fact", "value", value="the harbour opens at six")
    ask = rig.add("ask", "value", value="harbour?")
    rig.add("a", "agent", name="scout", memory_dir=str(tmp_path))
    rig.wire("fact.out", "a.remember")
    rig.wire("ask.out", "a.question")
    rig.tick()
    assert "six" in says(rig, "a")["out"]
    ask.set("when is the harbour open?")
    rig.tick()
    assert rig.part("a")._agent.memory.stats()["entries"] == 1
    fact.set("the harbour closes at nine")
    rig.tick()
    assert rig.part("a")._agent.memory.stats()["entries"] == 2


class TestApprove:
    @pytest.fixture
    def desk(self, tmp_path):
        return tmp_path / "desk"

    def build(self, clock, desk, value="publish this"):
        rig = Rig(clock=clock, background=False)
        source = rig.add("v", "value", value=value)
        rig.add("gate", "approve", folder=str(desk))
        passed = []
        rig.add("post", lambda x: passed.append(x))
        rig.wire("v.out", "gate.value")
        rig.wire("gate.approved", "post.x")
        return rig, source, passed

    def test_nothing_passes_until_someone_says_so(self, clock, desk, capsys):
        rig, _, passed = self.build(clock, desk)
        for _ in range(3):
            rig.tick()
        assert passed == []
        assert main(["approve", str(desk)]) == 0
        id, _, value = capsys.readouterr().out.strip().partition("  ")
        assert value == "publish this"
        assert main(["approve", str(desk), id]) == 0
        for _ in range(3):
            rig.tick()
        assert passed == ["publish this"]  # once

    def test_refused(self, clock, desk):
        rig, _, passed = self.build(clock, desk)
        rig.tick()
        assert main(["approve", str(desk), "--refuse", says(rig, "gate")["waiting"]]) == 0
        rig.tick()
        assert passed == [] and says(rig, "gate")["refused"] == "publish this"

    def test_two_decisions_at_once_both_count(self, clock, desk):
        rig, source, passed = self.build(clock, desk, "one")
        rig.tick()
        source.set("two")
        rig.tick()
        for file in list((desk / "waiting").iterdir()):
            file.replace(desk / "approved" / file.name)
        for _ in range(3):
            rig.tick()
        assert sorted(passed) == ["one", "two"]

    def test_a_changed_or_made_up_proposal_does_not_pass(self, clock, desk):
        rig, _, passed = self.build(clock, desk)
        rig.tick()
        (file,) = (desk / "waiting").iterdir()
        entry = json.loads(file.read_text())
        (desk / "approved" / file.name).write_text(json.dumps({**entry, "value": "something else"}))
        (desk / "approved" / "abc123.json").write_text(json.dumps({"id": "abc123", "value": "x"}))
        for _ in range(4):
            rig.tick()
        assert passed == []

    def test_the_same_decision_does_not_count_twice(self, clock, desk):
        rig, _, passed = self.build(clock, desk)
        rig.tick()
        (file,) = (desk / "waiting").iterdir()
        text = file.read_text()
        for _ in range(3):
            (desk / "approved" / file.name).write_text(text)
            rig.tick()
        assert passed == ["publish this"]

    def test_proposals_outlive_a_restart(self, clock, desk):
        rig, _, _ = self.build(clock, desk)
        rig.tick()
        rig.stop()
        again, _, passed = self.build(clock, desk, "a second one")
        (file,) = (desk / "waiting").iterdir()
        file.replace(desk / "approved" / file.name)
        again.tick()
        assert passed == ["publish this"]

    def test_an_id_does_not_lead_elsewhere(self, clock, desk):
        rig, _, _ = self.build(clock, desk)
        rig.tick()
        assert main(["approve", str(desk), "../../etc/passwd"]) == 2


def test_midi(rig, clock, tmp_path):
    rig.add("w", "wave", low=0, high=10, period=2)
    rig.add("v", "value", value=99)
    rig.add("tape", "midi", path=str(tmp_path / "t.mid"), tracks={"w": [0, 10], "light é": [0, 1]})
    rig.wire("w.out", "tape.w")
    rig.wire("v.out", "tape.light é")
    for _ in range(3):
        rig.tick()
        clock.now += 1
    rig.stop()
    raw = (tmp_path / "t.mid").read_bytes()
    assert raw[:14] == b"MThd\x00\x00\x00\x06\x00\x01\x00\x03\x01\xe0"
    # 0 at the start, 127 after a second (960 ticks), 0 again.
    assert b"\x00\xb0\x01\x00\x87\x40\xb0\x01\x7f\x87\x40\xb0\x01\x00\x00\xff\x2f\x00" in raw
    assert "light é".encode() in raw and b"\x00\xb1\x01\x7f" in raw
    with pytest.raises(RigError, match="range of a"):
        rig.add("x", "midi", path="x", tracks={"a": [1, 0]})


def test_the_press_waits_for_its_editor(clock, server, tmp_path, monkeypatch):
    """The whole example: read, write, wait for a person, send."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FEED_URL", server.url + "/feed")
    monkeypatch.setenv("HOOK_URL", server.url + "/hook")
    monkeypatch.setenv("SUPERINSTANCE_MODEL", "m")
    monkeypatch.setenv("SUPERINSTANCE_BASE_URL", server.url)
    server.usual = lambda path, body: (
        (200, {}, {"items": [{"title": "Tide turns"}]})
        if path.endswith("/feed")
        else Server.usual(path, body)
    )
    rig = Rig.load(EXAMPLES / "press.json", clock=clock, background=False)
    rig.tick()
    rig.tick()
    sent = [r for r in server.requests if r[0].endswith("/hook")]
    assert sent == [] and "Tide turns" in server.requests[1][2]["messages"][0]["content"]
    main(["approve", "press-desk", says(rig, "editor")["waiting"]])
    rig.tick()
    rig.stop()
    assert [r[2] for r in server.requests if r[0].endswith("/hook")] == [{"text": "hello"}]
