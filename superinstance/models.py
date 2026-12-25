"""Talk to a language model, wherever it runs.

One small client for three kinds of place:

- on this machine: Ollama, LM Studio, llama.cpp, vLLM
- on the local network: any of those on another computer
- in the cloud: any service that speaks the OpenAI chat API, or Anthropic's

No service is the default. Which one to use is a setting, and changing it
changes no code:

    export SUPERINSTANCE_MODEL=ollama/llama3.2
    export SUPERINSTANCE_MODEL=ollama/llama3.2,openrouter/some/model   # in this order

or, for any other server that speaks the OpenAI chat API:

    export SUPERINSTANCE_BASE_URL=http://192.168.1.20:8000/v1
    export SUPERINSTANCE_MODEL=the-name-it-serves
    export SUPERINSTANCE_API_KEY=...        # only if it asks for one

Uses the standard library only.
"""

from __future__ import annotations

import ipaddress
import json
import os
import time
import urllib.error
import urllib.request
import warnings
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Protocol, cast, runtime_checkable
from urllib.parse import urlsplit, urlunsplit

from .exceptions import ModelError

Message = Mapping[str, str]


@dataclass(frozen=True)
class Service:
    """Where a service lives, and the variable its key is usually kept in."""

    base_url: str
    key_env: str | None = None
    api: str = "openai"


#: Names that can stand before the slash in ``service/model``. This is a list
#: of addresses and nothing more: ``Model(name, base_url)`` reaches any other.
SERVICES: dict[str, Service] = {
    # on this machine, or with host= on another one nearby
    "ollama": Service("http://localhost:11434/v1"),
    "lmstudio": Service("http://localhost:1234/v1"),
    "llamacpp": Service("http://localhost:8080/v1"),
    "vllm": Service("http://localhost:8000/v1", "VLLM_API_KEY"),
    # in the cloud
    "anthropic": Service("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY", "anthropic"),
    "deepinfra": Service("https://api.deepinfra.com/v1/openai", "DEEPINFRA_API_KEY"),
    "deepseek": Service("https://api.deepseek.com", "DEEPSEEK_API_KEY"),
    "gemini": Service("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "groq": Service("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "mistral": Service("https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
    "openai": Service("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "openrouter": Service("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "together": Service("https://api.together.ai/v1", "TOGETHER_API_KEY"),
}


@runtime_checkable
class Chat(Protocol):
    """Anything with this method can answer for an agent."""

    def chat(self, messages: Sequence[Message]) -> str: ...


@dataclass(frozen=True)
class Model:
    """A model at an address.

    Example:
        >>> Model("llama3.2", "http://gpu-box.local:11434/v1")
        Model('llama3.2' at http://gpu-box.local:11434/v1)
    """

    name: str
    base_url: str
    api_key: str | None = field(default=None, repr=False)
    api: str = "openai"
    timeout: float = 60.0
    #: Tries after the first, when the server is busy or does not answer.
    retries: int = 2
    #: Sent only when set; otherwise the server's own default holds.
    max_tokens: int | None = None
    temperature: float | None = None
    #: Added to the request as it is, for whatever a server offers beyond this.
    options: Mapping[str, Any] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if not self.name:
            raise ModelError("a model needs a name")
        if self.api not in ("openai", "anthropic"):
            raise ModelError(f"api must be 'openai' or 'anthropic', not {self.api!r}")
        url = urlsplit(self.base_url)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ModelError(f"not an http address: {self.base_url!r}")
        if url.username or url.password:
            raise ModelError("put the key in api_key, not in the address")
        if self.api_key and url.scheme == "http" and not _is_nearby(url.hostname):
            raise ModelError(
                f"{url.hostname} is not on this network, and http would send the key "
                "where others can read it: use https"
            )
        object.__setattr__(self, "base_url", self.base_url.rstrip("/"))

    @classmethod
    def at(cls, spec: str, *, host: str | None = None, **settings: Any) -> Model:
        """A model by ``service/model``, such as ``ollama/llama3.2``.

        ``host`` points a local service at another computer:
        ``Model.at("ollama/llama3.2", host="gpu-box.local")``.
        """
        service_name, slash, name = spec.strip().partition("/")
        service = SERVICES.get(service_name)
        if not slash or not name or service is None:
            raise ModelError(
                f"{spec!r} is not service/model with a service of {', '.join(sorted(SERVICES))}. "
                "For another server, give its address: SUPERINSTANCE_BASE_URL, "
                "or Model(name, base_url)"
            )
        base_url = service.base_url
        if host:
            url = urlsplit(base_url)
            if url.scheme != "http":
                raise ModelError(f"{service_name} is not a server you run, so host= means nothing")
            netloc = host if ":" in host else f"{host}:{url.port}"
            base_url = urlunsplit(url._replace(netloc=netloc))
        if "api_key" not in settings and service.key_env:
            settings["api_key"] = os.environ.get(service.key_env) or None
        if service.base_url.startswith("https") and not settings.get("api_key"):
            raise ModelError(f"{service_name} needs a key: set {service.key_env}")
        return cls(name, base_url, api=service.api, **settings)

    def but(self, **settings: Any) -> Model:
        """The same model with some settings changed."""
        return replace(self, **settings)

    def chat(self, messages: Sequence[Message]) -> str:
        """Send a conversation, get the text of the answer."""
        body: dict[str, Any] = {"model": self.name}
        if self.temperature is not None:
            body["temperature"] = self.temperature
        if self.api == "anthropic":
            system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
            if system:
                body["system"] = system
            body["messages"] = [dict(m) for m in messages if m["role"] != "system"]
            body["max_tokens"] = self.max_tokens or 1024  # this one has no default
            answer = self._post("/messages", {**body, **self.options})
            parts = _dig(answer, "content")
            text: str = "".join(p.get("text") or "" for p in parts if p.get("type") == "text")
        else:
            body["messages"] = [dict(m) for m in messages]
            if self.max_tokens is not None:
                # OpenAI renamed this; the servers that copy it mostly did not.
                key = (
                    "max_completion_tokens"
                    if urlsplit(self.base_url).hostname == "api.openai.com"
                    else "max_tokens"
                )
                body[key] = self.max_tokens
            answer = self._post("/chat/completions", {**body, **self.options})
            text = _dig(answer, "choices", 0, "message").get("content") or ""
            if isinstance(text, list):
                text = "".join(p.get("text") or "" for p in text if isinstance(p, dict))
        if not text.strip():
            raise ModelError(f"{self} answered without any text")
        return str(text).strip()

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector for each text, in the same order."""
        if self.api == "anthropic":
            raise ModelError("Anthropic's API has no embeddings: choose another model for search")
        answer = self._post(
            "/embeddings", {"model": self.name, "input": list(texts), **self.options}
        )
        rows = sorted(_dig(answer, "data"), key=lambda row: row.get("index", 0))
        if len(rows) != len(texts):
            raise ModelError(f"{self} gave {len(rows)} vectors for {len(texts)} texts")
        return [_dig(row, "embedding") for row in rows]

    def _post(self, path: str, body: Mapping[str, Any]) -> Any:
        headers = {"Content-Type": "application/json", "User-Agent": "superinstance"}
        if self.api == "anthropic":
            headers["anthropic-version"] = "2023-06-01"
            if self.api_key:
                headers["x-api-key"] = self.api_key
        elif self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        headers.update(self.headers)
        data = json.dumps(body).encode()
        for left in range(self.retries, -1, -1):
            request = urllib.request.Request(self.base_url + path, data, headers, method="POST")
            wait = 0.5 * 2 ** (self.retries - left)
            try:
                with _opener.open(request, timeout=self.timeout) as response:
                    raw = response.read()
            except urllib.error.HTTPError as error:
                with error:
                    said = error.read(500).decode("utf-8", "replace").strip()
                if left and error.code in (408, 429, 500, 502, 503, 504, 529):
                    time.sleep(_retry_after(error) or wait)
                    continue
                if 300 <= error.code < 400:
                    said = f"it moved to {error.headers.get('Location')}: use that address"
                raise ModelError(self._hide(f"{self} said {error.code}: {said}")) from None
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                if left:
                    time.sleep(wait)
                    continue
                reason = getattr(error, "reason", None) or error
                raise ModelError(f"{self} did not answer: {reason}") from None
            try:
                return json.loads(raw)
            except ValueError:
                raise ModelError(f"{self} did not answer in JSON; is the address right?") from None
        raise AssertionError("unreachable")

    def _hide(self, text: str) -> str:
        """Some servers repeat the key they were given."""
        return text.replace(self.api_key, "[key]") if self.api_key else text

    def __repr__(self) -> str:
        return f"Model({self.name!r} at {self.base_url})"

    __str__ = __repr__


@dataclass(frozen=True)
class FirstThatAnswers:
    """Several models, asked in order until one answers.

    Put the one you would rather use first: the local one, then the cloud.
    """

    models: tuple[Chat, ...]

    def __init__(self, *models: Chat):
        if not models:
            raise ModelError("no models to ask")
        object.__setattr__(self, "models", models)

    def chat(self, messages: Sequence[Message]) -> str:
        said = []
        for model in self.models:
            try:
                return model.chat(messages)
            except ModelError as error:
                said.append(str(error))
        raise ModelError("no model answered. " + " | ".join(said))


@dataclass(frozen=True)
class _Function:
    """A plain function, taken as a model."""

    function: Callable[[Sequence[Message]], str]

    def chat(self, messages: Sequence[Message]) -> str:
        return str(self.function(messages))


ModelLike = Chat | Callable[[Sequence[Message]], str] | str | None


def find_model(model: ModelLike = None) -> Chat | None:
    """Make sense of whatever was given for a model.

    A string is ``service/model``, or several with commas between them. A
    function takes the messages and returns text. ``None`` and ``"default"``
    mean the environment, and ``None`` comes back when nothing is set there.
    """
    if model is None or model == "default":
        return cast("Chat | None", _from_environment("SUPERINSTANCE_MODEL"))
    if isinstance(model, str):
        found = [Model.at(spec) for spec in model.split(",") if spec.strip()]
        if not found:
            raise ModelError("an empty string is not a model")
        return found[0] if len(found) == 1 else FirstThatAnswers(*found)
    if isinstance(model, Chat):
        return model
    if callable(model):
        return _Function(model)
    raise ModelError(f"cannot use {type(model).__name__} as a model")


def find_embedder(model: Model | str | None = None) -> Model | None:
    """The model that turns text into vectors for ``search``, if one is set.

    Exactly one: vectors from two models cannot be compared.
    """
    if isinstance(model, str):
        return Model.at(model)
    if model is not None:
        return model
    return cast("Model | None", _from_environment("SUPERINSTANCE_EMBED_MODEL"))


def _from_environment(variable: str) -> Any:
    name = os.environ.get(variable, "").strip()
    base_url = os.environ.get("SUPERINSTANCE_BASE_URL", "").strip()
    if name and base_url:
        # With an address given, the name is taken as it stands. A server at
        # home may well serve "openai/gpt-oss-20b", and that must not turn
        # into a request to OpenAI.
        return Model(
            name,
            base_url,
            api_key=os.environ.get("SUPERINSTANCE_API_KEY") or None,
            api=os.environ.get("SUPERINSTANCE_API", "openai"),
        )
    if name:
        return Model.at(name) if variable == "SUPERINSTANCE_EMBED_MODEL" else find_model(name)
    if base_url and variable == "SUPERINSTANCE_MODEL":
        raise ModelError("SUPERINSTANCE_BASE_URL is set, but not SUPERINSTANCE_MODEL")
    return _as_before(variable)


def _as_before(variable: str) -> Model | None:
    """Up to 0.1.2, a DeepInfra key alone was enough, and it still is."""
    key = os.environ.get("DEEPINFRA_API_KEY") or os.environ.get("DEEPINFRA_KEY")
    if not key:
        return None
    name = (
        "BAAI/bge-base-en-v1.5"
        if variable == "SUPERINSTANCE_EMBED_MODEL"
        else "deepseek-ai/DeepSeek-V4-Flash"
    )
    warnings.warn(
        f"using DeepInfra because its key is set. Say so with {variable}=deepinfra/{name}, "
        "or name another model; the key alone will stop being enough in 1.0",
        DeprecationWarning,
        stacklevel=4,
    )
    return Model(name, SERVICES["deepinfra"].base_url, api_key=key)


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the key along to wherever it points."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_opener = urllib.request.build_opener(_NoRedirects)


def _is_nearby(host: str) -> bool:
    """On this machine or the local network, as far as the name can tell."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host or host.endswith(
            (".local", ".lan", ".home", ".internal", ".home.arpa")
        )
    # 100.64/10 is what Tailscale and the like hand out.
    return (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or (address.version == 4 and address in ipaddress.ip_network("100.64.0.0/10"))
    )


def _retry_after(error: urllib.error.HTTPError) -> float | None:
    try:
        return min(max(float(error.headers["Retry-After"]), 0.0), 30.0)
    except (TypeError, ValueError):
        return None


def _dig(value: Any, *path: str | int) -> Any:
    for step in path:
        try:
            value = value[step]
        except (KeyError, IndexError, TypeError):
            raise ModelError(f"the answer has no {step!r}: {json.dumps(value)[:200]}") from None
    return value
