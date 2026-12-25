"""Models on this machine, on the network and in the cloud.

A small server on localhost plays every part, so what is checked is what
goes over the wire.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from superinstance import Agent, FirstThatAnswers, Fleet, Model, ModelError
from superinstance.memory import AgentMemory
from superinstance.models import SERVICES, find_embedder, find_model

USER = [{"role": "user", "content": "hi"}]


class Server:
    """Answers with whatever ``script`` holds next, and keeps the requests."""

    def __init__(self):
        self.requests = []
        self.script = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length)) if length else None
                outer.requests.append((self.path, dict(self.headers), body))
                status, headers, reply = (
                    outer.script.pop(0) if outer.script else outer.usual(self.path, body)
                )
                raw = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST  # noqa: N815

            def log_message(self, *args):
                pass

        self.http = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}/v1"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    @staticmethod
    def usual(path, body):
        if path.endswith("/messages"):
            return (
                200,
                {},
                {
                    "content": [
                        {"type": "thinking", "thinking": "hm"},
                        {"type": "text", "text": "hello"},
                    ]
                },
            )
        if path.endswith("/embeddings"):
            # Two dimensions: how much it is about cats, and about boats.
            rows = [
                {
                    "index": i,
                    "embedding": [1.0 + 9 * ("kitten" in t or "cat" in t), 1.0 + 9 * ("sail" in t)],
                }
                for i, t in enumerate(body["input"])
            ]
            return 200, {}, {"data": rows[::-1]}
        return 200, {}, {"choices": [{"message": {"content": " hello "}}]}


@pytest.fixture
def server():
    s = Server()
    yield s
    s.http.shutdown()
    s.http.server_close()


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    waits = []
    monkeypatch.setattr("superinstance.models.time.sleep", waits.append)
    return waits


class TestWire:
    def test_openai_chat(self, server):
        assert Model("m", server.url, api_key="k").chat(USER) == "hello"
        path, headers, body = server.requests[0]
        assert path == "/v1/chat/completions"
        assert headers["Authorization"] == "Bearer k"
        assert body == {"model": "m", "messages": USER}  # nothing that was not asked for

    def test_no_key_no_header(self, server):
        Model("m", server.url).chat(USER)
        assert "Authorization" not in server.requests[0][1]

    def test_settings_options_and_headers(self, server):
        Model(
            "m",
            server.url,
            temperature=0,
            max_tokens=5,
            options={"seed": 7},
            headers={"X-Title": "t"},
        ).chat(USER)
        _, headers, body = server.requests[0]
        assert (body["temperature"], body["max_tokens"], body["seed"]) == (0, 5, 7)
        assert headers["X-Title"] == "t"

    def test_anthropic_chat(self, server):
        model = Model("m", server.url, api_key="k", api="anthropic")
        assert model.chat([{"role": "system", "content": "be brief"}, *USER]) == "hello"
        path, headers, body = server.requests[0]
        assert path == "/v1/messages"
        assert (headers["X-Api-Key"], headers["Anthropic-Version"]) == ("k", "2023-06-01")
        assert "Authorization" not in headers
        assert body == {"model": "m", "system": "be brief", "messages": USER, "max_tokens": 1024}

    def test_embeddings_come_back_in_order(self, server):
        assert Model("e", server.url).embed(["a cat", "a sail"]) == [[10.0, 1.0], [1.0, 10.0]]
        with pytest.raises(ModelError, match="no embeddings"):
            Model("e", server.url, api="anthropic").embed(["x"])


class TestTrouble:
    def test_busy_then_fine(self, server, no_waiting):
        server.script = [(429, {"Retry-After": "3"}, {}), (503, {}, {})]
        assert Model("m", server.url).chat(USER) == "hello"
        assert no_waiting == [3.0, 1.0]

    def test_a_refusal_is_not_tried_again(self, server):
        server.script = [(401, {}, {"error": "bad key secret-key"})]
        with pytest.raises(ModelError, match="said 401") as caught:
            Model("m", server.url, api_key="secret-key").chat(USER)
        assert len(server.requests) == 1
        assert "secret-key" not in str(caught.value)

    def test_nobody_home(self):
        with pytest.raises(ModelError, match="did not answer"):
            Model("m", "http://127.0.0.1:9/v1", retries=1).chat(USER)

    @pytest.mark.parametrize(
        "reply, message",
        [
            (b"<html>", "JSON"),
            ({}, "'choices'"),
            ({"choices": [{"message": {"content": None}}]}, "without any text"),
        ],
    )
    def test_strange_answers(self, server, reply, message):
        server.script = [(200, {}, reply)]
        with pytest.raises(ModelError, match=message):
            Model("m", server.url).chat(USER)

    def test_a_redirect_does_not_take_the_key_along(self, server):
        other = Server()
        try:
            for code in (302, 307):
                server.script = [(code, {"Location": other.url + "/chat/completions"}, {})]
                with pytest.raises(ModelError, match="it moved to"):
                    Model("m", server.url, api_key="k").chat(USER)
            assert other.requests == []
        finally:
            other.http.shutdown()
            other.http.server_close()

    def test_the_key_stays_out_of_sight(self):
        model = Model("m", "https://api.example.com/v1", api_key="secret-key")
        assert "secret-key" not in repr(model) + str(model)

    @pytest.mark.parametrize(
        "host",
        [
            "localhost",
            "127.0.0.1",
            "[::1]",
            "192.168.1.20",
            "10.0.0.5",
            "100.101.102.103",
            "gpu-box",
            "gpu-box.local",
        ],
    )
    def test_a_key_may_use_http_nearby(self, host):
        assert Model("m", f"http://{host}:8000/v1", api_key="k")

    @pytest.mark.parametrize("host", ["api.example.com", "8.8.8.8"])
    def test_but_not_across_the_internet(self, host):
        with pytest.raises(ModelError, match="use https"):
            Model("m", f"http://{host}/v1", api_key="k")

    @pytest.mark.parametrize(
        "url", ["", "localhost:1234", "file:///etc/passwd", "https://me:pw@example.com"]
    )
    def test_not_an_address(self, url):
        with pytest.raises(ModelError):
            Model("m", url)


class TestFinding:
    def test_every_service_can_be_named(self, monkeypatch):
        for name, service in SERVICES.items():
            if service.key_env:
                monkeypatch.setenv(service.key_env, "k")
            model = Model.at(f"{name}/org/some-model")
            assert (model.name, model.base_url) == ("org/some-model", service.base_url)

    def test_a_cloud_service_without_its_key(self):
        with pytest.raises(ModelError, match="set OPENAI_API_KEY"):
            Model.at("openai/x")

    def test_a_local_service_on_another_computer(self):
        assert (
            Model.at("ollama/x", host="gpu-box.local").base_url == "http://gpu-box.local:11434/v1"
        )
        assert Model.at("ollama/x", host="10.0.0.5:9000").base_url == "http://10.0.0.5:9000/v1"
        with pytest.raises(ModelError, match="host= means nothing"):
            Model.at("groq/x", host="gpu-box")

    @pytest.mark.parametrize("spec", ["gpt", "ollama/", "/x", "nobody/x", ""])
    def test_names_that_say_too_little(self, spec):
        with pytest.raises(ModelError):
            find_model(spec)

    def test_nothing_set_nothing_found(self):
        assert find_model() is None
        assert find_embedder() is None

    def test_from_the_environment(self, monkeypatch):
        monkeypatch.setenv("SUPERINSTANCE_MODEL", "ollama/a, lmstudio/b")
        found = find_model()
        assert isinstance(found, FirstThatAnswers)
        assert [m.base_url for m in found.models] == [
            "http://localhost:11434/v1",
            "http://localhost:1234/v1",
        ]

    def test_with_an_address_the_name_is_only_a_name(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "cloud")
        monkeypatch.setenv("SUPERINSTANCE_BASE_URL", "http://10.0.0.5:8000/v1")
        monkeypatch.setenv("SUPERINSTANCE_MODEL", "openai/gpt-oss-20b")
        found = find_model()
        assert (found.name, found.base_url, found.api_key) == (
            "openai/gpt-oss-20b",
            "http://10.0.0.5:8000/v1",
            None,
        )

    def test_an_address_without_a_model(self, monkeypatch):
        monkeypatch.setenv("SUPERINSTANCE_BASE_URL", "http://10.0.0.5:8000/v1")
        with pytest.raises(ModelError, match="not SUPERINSTANCE_MODEL"):
            find_model()

    def test_a_deepinfra_key_alone_still_works_and_says_so(self, monkeypatch):
        monkeypatch.setenv("DEEPINFRA_API_KEY", "k")
        with pytest.warns(DeprecationWarning, match="SUPERINSTANCE_MODEL=deepinfra/"):
            assert find_model().base_url == SERVICES["deepinfra"].base_url
        monkeypatch.setenv("SUPERINSTANCE_MODEL", "ollama/x")
        assert find_model().base_url == SERVICES["ollama"].base_url


class TestInOrder:
    def test_the_next_one_steps_in(self, server):
        away = Model("away", "http://127.0.0.1:9/v1", retries=0)
        assert FirstThatAnswers(away, Model("m", server.url)).chat(USER) == "hello"

    def test_all_gone(self):
        away = Model("away", "http://127.0.0.1:9/v1", retries=0)
        with pytest.raises(ModelError, match="no model answered.*away.*away"):
            FirstThatAnswers(away, away).chat(USER)


class TestAgents:
    def test_an_agent_asks_its_model(self, server, tmp_path):
        agent = Agent("scout", memory_dir=tmp_path, model=Model("m", server.url))
        agent.remember("The harbour opens at six")
        assert agent.ask("When?") == "hello"
        system, user = server.requests[0][2]["messages"]
        assert "The harbour opens at six" in system["content"]
        assert user == {"role": "user", "content": "When?"}

    def test_a_function_will_do(self, tmp_path):
        agent = Agent(
            "scout", memory_dir=tmp_path, model=lambda messages: messages[-1]["content"].upper()
        )
        agent.remember("x")
        assert agent.ask("when?") == "WHEN?"
        assert agent.spawn("look").ask("again?") == "AGAIN?"

    def test_each_agent_its_own(self, server, tmp_path):
        fleet = Fleet("f", memory_dir=tmp_path)
        a = fleet.create_agent("a", model=Model("one", server.url))
        b = fleet.create_agent("b", model=Model("two", server.url))
        for agent in (a, b):
            agent.remember("x")
            agent.ask("?")
        assert [r[2]["model"] for r in server.requests] == ["one", "two"]
        assert "one" in fleet.status().agents[0]["config"]["model"]

    def test_when_the_model_is_away_memory_answers_and_it_shows(self, tmp_path, caplog):
        agent = Agent(
            "scout", memory_dir=tmp_path, model=Model("m", "http://127.0.0.1:9/v1", retries=0)
        )
        agent.remember("The harbour opens at six")
        assert "six" in agent.ask("harbour?")
        assert isinstance(agent.model_error, ModelError)
        assert "answers from memory alone" in caplog.text

    def test_a_long_memory_is_cut_at_the_old_end(self, server, tmp_path):
        agent = Agent("scout", memory_dir=tmp_path, model=Model("m", server.url))
        agent.remember("oldest")
        for i in range(400):
            agent.remember(f"fact {i} " + "x" * 60)
        agent.ask("?")
        prompt = server.requests[0][2]["messages"][0]["content"]
        assert "fact 399" in prompt and "oldest" not in prompt and len(prompt) < 21_000

    def test_search_by_meaning_and_without(self, server, tmp_path):
        memory = AgentMemory("m", tmp_path, embedder=Model("e", server.url))
        memory.remember("raise the sail")
        memory.remember("feed the cat")
        assert "cat" in memory.search("kitten")[0]
        assert memory.search("kitten", semantic=False) == []
        memory.embedder = Model("e", "http://127.0.0.1:9/v1", retries=0)
        assert memory.search("feed") and memory.search("kitten") == []


class TestMemoryKeepsItsWord:
    def test_the_last_value_counts(self, tmp_path):
        memory = AgentMemory("m", tmp_path)
        memory.store("tide", "low")
        memory.store("tide", "high → now")
        assert memory.retrieve("tide") == "high → now"

    def test_a_fact_of_several_lines_stays_whole(self, tmp_path):
        memory = AgentMemory("m", tmp_path)
        memory.remember("first\nsecond")
        assert "second" in memory.recall("first")

    @pytest.mark.parametrize("name", ["../up", "a/b", "a\\b", "..", ""])
    def test_a_name_does_not_leave_the_folder(self, name, tmp_path):
        with pytest.raises(ValueError):
            AgentMemory(name, tmp_path)

    def test_an_agent_needs_a_name(self):
        with pytest.raises(ValueError, match="needs a name"):
            Agent()
