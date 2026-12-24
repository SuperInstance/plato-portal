# SuperInstance

<img src="https://img.shields.io/badge/license-MIT-00E6D6?style=flat-square&labelColor=0a0a0f">

> **γ + η = C** is the long-term design direction for the SuperInstance fleet, not a feature of the current SDK. See [Where this is going](#where-this-is-going).

<p align="center"><img src="https://raw.githubusercontent.com/SuperInstance/plato-portal/main/assets/images/hero.jpg" alt="A portal of markdown memory aboard the ship" width="640"></p>

---

## What SuperInstance is today

SuperInstance is a **Python SDK for persistent, multi-agent systems**. It gives you:

- **Agents with long-term memory** stored as markdown files on disk.
- A simple **in-memory fleet** for creating, tagging, broadcasting to, and dispatching among agents.
- A **thread-safe LRU cache** for reusing agent instances with TTL eviction.
- **Any language model you like**: on this machine, on your network or in the cloud. No service is built in as the default, and without a model everything but the thinking still works.
- **Rigs**: small parts that connect into an application, and a way to pack only those it uses.
- **No dependencies.** The standard library is enough.

The current codebase is a small, tested SDK — not the full distributed fleet described in the roadmap.

## Quick start

```bash
pip install superinstance
```

Or, to work on the SDK itself:

```bash
git clone https://github.com/SuperInstance/plato-portal.git
cd plato-portal
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### Create an agent with persistent memory

```python
from superinstance import Agent

agent = Agent("researcher")
agent.remember("User prefers Python examples", category="preference")

print(agent.recall("Python"))
# - [2026-07-08T...] [preference] User prefers Python examples
```

Agent memories are written to `~/.superinstance/agents/{name}/` by default. You can change the location with `memory_dir=`.

### Build a fleet

```python
from superinstance import Fleet

fleet = Fleet("my_team")
fleet.create_agent("scout", tags=["research"])
fleet.create_agent("writer", tags=["content"])

fleet.broadcast("New project started")
```

### Cache agent instances

```python
from superinstance import get_agent

a1 = get_agent("coder")
a2 = get_agent("coder")

assert a1 is a2  # reused from the LRU cache
```

### Give an agent a model

`agent.ask()` answers from memory by searching for words. Name a model, and the model answers from the same memories. Which one is a setting, so changing your mind changes no code:

```bash
# On this machine: Ollama, LM Studio, llama.cpp or vLLM at their usual ports
export SUPERINSTANCE_MODEL=ollama/llama3.2

# In the cloud: the service, a slash, and the model's name there
export SUPERINSTANCE_MODEL=openrouter/some-lab/some-model   # with OPENROUTER_API_KEY

# The one at home first, and the cloud when it is asleep
export SUPERINSTANCE_MODEL=ollama/llama3.2,openrouter/some-lab/some-model

# Anywhere else that speaks the OpenAI chat API, such as a box on your network
export SUPERINSTANCE_BASE_URL=http://192.168.1.20:8000/v1
export SUPERINSTANCE_MODEL=the-name-it-serves
export SUPERINSTANCE_API_KEY=...                            # only if it asks for one
```

| Before the slash | Where | Key |
|---|---|---|
| `ollama`, `lmstudio`, `llamacpp`, `vllm` | this machine, or another with `host=` | none (`VLLM_API_KEY` if you set one up) |
| `anthropic`, `deepinfra`, `deepseek`, `gemini`, `groq`, `mistral`, `openai`, `openrouter`, `together` | the cloud | `ANTHROPIC_API_KEY`, `DEEPINFRA_API_KEY` and so on |

The table is only a list of addresses. Anything not in it works by its address.

In code, each agent can have its own:

```python
from superinstance import Agent, FirstThatAnswers, Model

near = Model.at("ollama/llama3.2", host="gpu-box.local")
far = Model("some-model", "https://llm.example.com/v1", api_key="...")

scout = Agent("scout", model=near)
writer = Agent("writer", model=FirstThatAnswers(near, far))
parrot = Agent("parrot", model=lambda messages: messages[-1]["content"])  # any function will do

scout.remember("User likes concise answers", category="preference")
print(scout.ask("How should I answer?"))
```

When no model answers, the agent falls back to its memory, logs a warning, and keeps the reason in `agent.model_error`.

`agent.memory.search()` finds memories by meaning when `SUPERINSTANCE_EMBED_MODEL` names an embedding model, such as `ollama/nomic-embed-text`. Otherwise it searches the text.

Keys stay out of logs and error messages. They are never sent along a redirect, and never over plain `http` to a machine outside your network.

### Rig small parts together

An application is often a few small things in a row: read a sensor, smooth it, tell someone when it gets cold. Each is a *part*. Connect the ones you need and leave the rest ashore:

```python
from superinstance import Rig

rig = Rig("night watch")
rig.add("probe", "wave", low=2, high=9, period=8)   # until the real sensor arrives
rig.add("smooth", "mean", window=5)
rig.add("cold", "threshold", below=4, back=5)
rig.add("say", lambda temp: print(f"cold: {temp:.1f}"))

rig.wire("probe.out", "smooth.value")
rig.wire("smooth.out", "cold.value")
rig.wire("cold.crossed", "say.temp")
rig.run(seconds=10)
```

There are parts to fetch from and send to any web address, to ask a model or an agent, to wait for a person's yes, to steer, to log and to write MIDI. Your own functions are parts too. The same rig can be a JSON file, and then:

```bash
superinstance run rig.json --watch   # see each part work
superinstance pack rig.json app/     # a folder with this rig and only the code it needs
```

[docs/RIG.md](docs/RIG.md) tells the rest, with ideas for where it can go. Three rigs to start from are in [`examples/rigs`](examples/rigs).

## Real capabilities (tested)

| Capability | Where it lives |
|---|---|
| Agent creation and config | `superinstance/agent.py` |
| Persistent markdown memory (`SOUL.md`, `USER.md`, `MEMORY.md`, diary) | `superinstance/memory.py` |
| In-memory fleet registry, broadcast, dispatch | `superinstance/fleet.py` |
| Thread-safe LRU agent cache with TTL eviction | `superinstance/agent_cache.py` |
| Chat and embeddings from any OpenAI-style server, or Anthropic | `superinstance/models.py` |
| Rigs: parts, wires, feedback, failures, background work | `superinstance/rig.py`, `superinstance/parts/` |
| Packing a rig with only what it needs | `superinstance/pack.py` |
| Tests for the above | `tests/` |

## Scripts and helpers

The `scripts/` directory contains operational helpers, not the core SDK:

- `scripts/beachcomb.py` — scans GitHub forks for `message-in-a-bottle` folders and external contributors.
- `scripts/plato-backup.py` / `scripts/plato-recover.py` — backup and recovery client for an external PLATO room server.
- `scripts/fleet-watchdog.py` — local port-health monitor with Telegram/PLATO alerting.
- `scripts/dependency-scanner.py`, `scripts/generate-catalog.py`, `scripts/generate-indexes.py` — repo-catalog and cross-reference tooling.

## Where this is going

The following is the **roadmap vision** for SuperInstance. It is *not* implemented in this repository today.

### A distributed agent fleet

The goal is a fleet of agents running on heterogeneous hardware — cloud ARM, RTX workstations, Jetson edge devices, Telegram bots — coordinating through async protocols rather than living inside a single model context window.

### The bottle protocol

We want agent identity and state to survive runtime changes. The idea is that memory, task history, and relationships live in a protocol layer (“bottles”) rather than inside a specific process or container, so an agent can migrate from one shell to another without dying. Today, only ordinary filesystem persistence exists.

### The conservation law: γ + η = C

The fleet design is inspired by a budget constraint: generation cost (γ) plus innovation value (η) equals a constant budget (C). The aspiration is to make this tradeoff visible across agents and vessels, flag agents that burn budget without producing value, and tune the exchange rate through better tools and coordination. There is currently no code that measures or enforces this law.

### The ternary stack

The vision includes a large family of `ternary-*` Rust crates using balanced ternary `{-1, 0, +1}` arithmetic for signals, belief states, and efficient kernels. No ternary crates live in this repo today.

### Self-improvement loop

The planned harness would capture build failures as vectorized patterns, store them, and let future agents search that index before starting work. The current SDK does not include build harnessing or pattern extraction.

### Fleet-wide services

Planned components include PLATO rooms, t-minus scheduling, I2I and bottle messaging, a CoCapn auditor, keeper beaconing, and npm SDK packages. These are not present in the current codebase.

## About the names (plato-portal, superinstance, PLATO)

Three names meet in this repository, so here is the map:

- **The repo is `plato-portal`; the PyPI package it ships is
  [`superinstance`](https://pypi.org/project/superinstance/)** (see
  `pyproject.toml`). `pip install superinstance` installs the SDK described
  above.
- **PLATO** is this sketchbook's name for a shared tile-server memory: a
  **room** is a named collection on the server, a **tile** is one JSON record
  in it. This repository does **not** contain the PLATO server — the
  `scripts/plato-*.py` helpers are clients for an external one, as are the
  sibling packages
  [fishinglog-agent](https://github.com/SuperInstance/fishinglog-agent),
  [activeledger-agent](https://github.com/SuperInstance/activeledger-agent),
  and [reallog-agent](https://github.com/SuperInstance/reallog-agent)
  (default `http://localhost:8847`).
- **A PLATO tile is not an ActiveLog event.** The ActiveLog format
  ([cocapn-foundation](https://github.com/SuperInstance/cocapn-foundation),
  `activelog-spec`) is a different data model — an append-only,
  `(dev, seq)`-keyed event envelope with set-union merge — and the two are
  not interoperable today. Don't infer a bridge between them from the shared
  nautical vocabulary.

## Repository layout

| Path | What |
|---|---|
| `superinstance/` | The Python SDK (`Agent`, `Fleet`, `AgentMemory`, `Model`, `Rig` and its parts) |
| `tests/` | pytest suite for the SDK |
| `scripts/` | Operational helpers (backup, watchdog, catalog generation, etc.) |
| `schemas/` | JSON Schema / TypeScript type definitions |
| `docs/` | Documentation site |
| `assets/` | Fleet diagrams and icons |
| `message-in-a-bottle/` | Markdown convention for external agent introductions |
| `open-application/`, `open-mind/`, `open-parallel/`, `open-terminal/`, `open-tui/` | **Placeholder directories** — not yet implemented |

## Documentation

- `ARCHITECTURE.md` — architecture notes (mix of current and aspirational; read with the roadmap framing above)
- `MESH-ARCHITECTURE.md` — mesh networking between vessels (vision)
- `ROADMAP.md` — where the project is heading
- `CONTRIBUTING.md` — how to contribute
- `CHANGELOG.md` — release history
- `SECURITY.md` — security policy

## Contributing

Read `CONTRIBUTING.md` first.

The project follows **tabula plena**: start abundant, prune to clarity. PRs that add code must add documentation. PRs that remove dead code are welcome.

## License

MIT

---

*The crab inherits the shell. The forge shapes the steel. The right moment matters more than the right output.*
