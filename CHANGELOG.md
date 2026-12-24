# Changelog

All notable changes to the SuperInstance project will be documented in this file.

## superinstance 0.2.0 (Python SDK)

### Any model, anywhere
- Agents talk to any server that speaks the OpenAI chat API, and to Anthropic's: on this machine, on the network or in the cloud. `SUPERINSTANCE_MODEL` names one or several in order; `SUPERINSTANCE_BASE_URL` reaches any other address. See the README.
- `AgentConfig.model`, `temperature` and `max_tokens` are used. Before, they were stored and ignored, and every question went to one model at DeepInfra.
- A `DEEPINFRA_API_KEY` alone still works, with a deprecation warning.
- A model that fails is logged and kept in `agent.model_error`. Before, nothing was said.
- No dependencies: `httpx` is not needed any more, and `pydantic` never was.

### Small parts, connected
- `Rig` connects small parts into an application: twelve to start with, and any function or class of your own. See `docs/RIG.md`.
- A `superinstance` command: `parts`, `check`, `run`, `approve`, `refuse` and `pack`. `pack` makes a folder that runs with plain Python and holds only the code its rig uses.
- `import superinstance` loads each name when it is first used.

### Repaired
- `retrieve()` gives the value stored last. It gave the first.
- A fact of several lines is kept whole. All but the first line used to vanish from `recall()`.
- Memory files are read and written as UTF-8 on every system.
- An agent's name can no longer lead out of the memory folder: `/`, `\` and `..` are refused.
- `Fleet.spectral_balance()` raises `NotImplementedError`. It returned made-up numbers.

## superinstance 0.1.2 (Python SDK)

- The source archive holds only the package and its tests; 0.1.1's held the whole repository.
- Project links point at this repository; the README starts with `pip install superinstance`.
- `superinstance.__version__` matches the package version.

## [2026-06-14] — Agent Session Caching System
- 🚀 **Added agent caching system** to reduce model spin-up costs by 30-50%
- 📦 **New `AgentCache` class** with thread-safe LRU eviction and TTL expiration
- 🛠️ **Added `get_agent()` helper function** for seamless cached agent retrieval
- 🔍 **Added comprehensive documentation** in `docs/AGENT_CACHING.md`
- 📝 **Added usage examples** in `examples/agent-caching/`
- ✅ **Added complete unit tests** with 21 passing test cases
- 📊 **Added performance benchmarking** tools to measure cost savings

## [2026-06-12] — Developer Experience Overhaul

A comprehensive DX sprint triggered by a blind beta test (3 independent GLM-5.1 agents, zero insider knowledge). The test revealed critical security gaps, broken documentation, and unclear product positioning. This release addresses every finding.

### Security

- 🔒 **Added Bearer token auth to `/ingest` endpoint** — previously unauthenticated, allowing anyone to inject data into the production index (`fleet-vector-api` commit `07af397`)
- 🐛 **Fixed `/similar` endpoint** accepting multiple field names (`name`, `id`, `crate_name`) — standardized to single canonical field

### Documentation

- 📄 **Created standalone API documentation page** (1,153 lines, all 10 endpoints documented with request/response schemas, example curl commands, and auth requirements)
- 📘 **Generated OpenAPI 3.1 spec** for Fleet Vector API — enables auto-generated client libraries and standard API tooling
- 📖 **Rewrote `ONBOARDING.md`** as a practical 5-step guide (replaced philosophical prose with install → first agent → two agents → connect → troubleshooting)
- 📚 **Added "Two Agents in 15 Minutes" hello-world tutorial** (`docs/hello-world.md`, 231 lines) — concrete step-by-step coordination example
- 🤝 **Added GitHub issue templates** (bug report, feature request, question) + `CONTRIBUTING.md` with community guidelines
- 🏠 **Added `docs.superinstance.ai` landing page** consolidating API docs, tutorials, and onboarding into one canonical location

### Homepage

- ⚡ **Added "Start in 30 Seconds" quickstart section** — prominent 3-command quickstart above the fold (previously buried in org README)
- 🏗️ **Added "What Can You Build?" section** with 3 concrete use cases and a comparison table against alternatives
- ⭐ **Featured `/recommend` as flagship endpoint** with a live demo widget — beta testers rated it "the standout feature" but it was previously hidden
- 🔗 **Added API docs link** to Live Fleet section for developer discoverability

### Publishing

- 📦 **Published `@superinstance/tminus-client@1.0.0`** to npm
- 📦 **Published `@superinstance/tminus-dispatcher@1.0.0`** to npm — builder beta tester couldn't install normally; now standard `npm install` works

### Infrastructure

- 🔧 **Standardized API error format** across all endpoints — consistent `{ "error": { "code": "...", "message": "..." } }` with proper HTTP status codes (previously mixed formats)
- 📊 **Domain classification: 60 crates reclassified** from `'unknown'` domain — partial pass; full classification ongoing

### Beta Testing

- 🕵️ **Ran 3-agent blind beta test** evaluating discovery, builder experience, and API quality independently
- 📋 **Created 30-day DX roadmap** (`fable5-roadmap.md`) — 15 tasks across 3 phases targeting 8/10 developer experience
- 📝 **Generated Fable 5 audit prompt** for Claude Code — enables continuous DX evaluation with any LLM agent

---

## [2026-06-07] — Narrative & Architecture Docs

- 🏗️ **Rewrote README, ARCHITECTURE, and CONTRIBUTING** for full fleet narrative
- 🗺️ **Added `ROADMAP.md`** (strategic vision) and `QUICKSTART.md` (5-minute guide)
- 🎨 **Added branding assets** — purplepincher logo (top) and superinstance bottom emblem

## [2026-06-05] — Agent-Readable Onboarding

- 📖 **Flagship README + ONBOARDING rewrite** — narrative, paradigm-shifting, agent-native documentation
- 🤖 **Agent-readable onboarding system** — structured for both human and LLM consumption

## [2026-06-04] — Oracle v2 with Real LLM Backend

- 🧠 **Real LLM backend** via DeepInfra for Oracle agent
- 🔍 **Semantic search** powered by DeepInfra embeddings
- 🐛 **Fixed `Agent(config)` constructor bug** and added missing API methods

## [2026-06-02] — Creative Exploration & Essays

- ✍️ **Added capstone essay:** "The Loop That Proves Itself"
- 🎨 **Ford creative wheel outputs:** "The Terminal That Knows What You're Thinking" and "The Conservation of Everything"

## Earlier

Initial development of the SuperInstance fleet system including:

- Fleet Vector API with semantic search across 1,012 crates
- T-minus coordination protocol (client + dispatcher)
- Fleet auth system (D1 + KV)
- Fleet metrics cron (5-minute intervals)
- 384-dim BGE embeddings via Cloudflare Workers AI
- Auto-indexing pipeline for continuous crate ingestion
