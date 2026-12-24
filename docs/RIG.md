# Rigging: small parts, connected

> A ship carries the sails the voyage needs and leaves the others ashore. They stay in the locker, dry and labelled, for the day the voyage changes.

The [sequencer addendum](sequencer/midi-universal-time-axis-v2-addendum.md) found the right shape: everything is a **node** with inputs, parameters, a transform and outputs, and an application is a graph of them. This page takes that shape out of the sequencer and makes it the way any SuperInstance application is put together. The first half works today. The second half is ideas, and says so.

## What works today

`superinstance.rig` is the engine: one file, standard library only. A **part** does one thing. A **wire** leads an output to an input. A **rig** is the two together, and it can be written as a small JSON file.

```bash
superinstance parts                      # what is in the locker
superinstance parts threshold            # all about one part
superinstance check greenhouse.json      # does it fit together?
superinstance run greenhouse.json --watch
superinstance pack greenhouse.json app/  # only what this one needs
```

```json
{
  "rig": 1,
  "name": "night watch",
  "parts": {
    "probe":  {"part": "fetch", "settings": {"url": "http://probe.local/now", "pick": "temp_C"}, "every": 30},
    "smooth": {"part": "mean", "settings": {"window": 5}},
    "cold":   {"part": "threshold", "settings": {"below": 4, "back": 5}},
    "tell":   {"part": "send", "settings": {"url": "$HOOK_URL", "key": "text"}}
  },
  "wires": [
    {"from": "probe.out", "to": "smooth.value"},
    {"from": "smooth.out", "to": "cold.value"},
    {"from": "cold.crossed", "to": "tell.value"}
  ]
}
```

### The locker

| Part | What it does |
|---|---|
| `value`, `wave` | a setpoint; a stand-in for a sensor you do not have yet |
| `mean`, `threshold`, `pid` | smooth, raise an alarm, steer |
| `fetch`, `send` | read from and write to anything with an HTTP address |
| `model`, `agent` | ask a language model, anywhere it runs; ask an agent with a memory |
| `approve` | hold everything until a person has said yes |
| `log`, `midi` | keep it as lines of JSON, or as a MIDI file |

Any function can be a part. So can a class of your own, named in the file as `module:Class`, and so can a part from another package that lists it under `superinstance.parts`.

### How it stays small

- **Nothing is loaded that was not named.** Each part lives in a file of its own, and a name in the rig is what imports it. A rig of numbers never reads the code for the web, or for agents. A test holds us to it.
- **`pack` leaves the rest ashore.** It follows the imports of the parts you named and copies those files, a `run.py` and the rig into a folder that runs with plain Python. The puppet example takes 44 of 98 kB; the press example, which asks a model and waits for an editor, takes 60.
- **Growing is adding a line.** Name another part in `rig.json` and pack again. What was there stays as it was.

### How it holds together

- Wires decide the order, not the order in the file. A ring is an error that names the ring, unless one of its wires says `"feedback": true`; what that one carries arrives a tick later.
- A part runs when it has news. No news, no work.
- A part that fails is marked, and the others carry on. A slow one works in the background, and nobody stands still for it.
- `status()` is the short view for a person, `view()` the full one for whoever has to find out why. That is section 4 of the addendum: the dashboard and the mixer board.
- A setting written `"$NAME"` comes from the environment and is never saved.
- A rig file names code to run. Read one from a stranger the way you would read a script.

## The addendum's roadmap, item by item

| Asked for | Now |
|---|---|
| Node schema: inputs, parameters, transform, outputs | **Done**: `Part` |
| Edge format | **Done**: a wire, with its latest value, count and last 256 values |
| Compile the graph into a schedule; find cycles before running | **Done** |
| Feedback, one tick at a time | **Done**. Converging to a fixed point within a tick is not |
| Keep the graph as JSON | **Done** |
| A demo of virtual nodes with a real loop | **Done**: `examples/rigs/greenhouse.json` finds its 21 degrees and stays there |
| Graph to `.mid` | **Done**, one way: the `midi` part |
| Human dashboard | **A first one**, in the terminal: `run --watch` |
| Time spent in each part | **Done**. Delay along each wire is not |
| Run part of a graph by itself | **By hand**: a smaller rig file |
| Discovery, capability exchange, an ESP32 that announces itself | Not started. See "device" below |
| Flashing firmware | Not planned here. Tools that do only that do it better |
| `.mid` to graph | Not started |
| The spreadsheet, nodes as columns | Not here: that is what [quilt](https://github.com/SuperInstance/quilt) is |
| Finding nodes by likeness in an embedding space | Not started, and not needed before there are hundreds of them |
| An orchestrator that routes by itself | Not started. It should propose a rig file and pass it through `approve` |

## What could be built with it

The same parts, wired differently. **Bold** ones do not exist yet.

| For | Rig |
|---|---|
| A greenhouse, a cellar, an aquarium | **device** → `mean` → `pid` → **device**, with `threshold` → `send` beside it |
| A press desk | `fetch` → `model` → `approve` → `send` (in `examples/rigs`) |
| A stage: puppets, light, sound | **cue** → **ease** → **device**, and `midi` to look at it afterwards |
| A kitchen where everything is ready at once | **recipe** → **countdown** → `send` to a kitchen screen |
| A price or a tide turned into sound | `fetch` → **scale** → `midi` |
| A room that feels when a talk turns sour | chat → `send` to [elephant](https://github.com/SuperInstance/elephant) → `threshold` → `approve` |
| Something that watches the watchers | `fetch` on each service, `quiet_after`, → `send` |
| A class of thirty with one laptop | `wave` for the sensors, `log` for the results, and no hardware at all |
| A home helper that stays at home | `agent` with `ollama/...`, and no wire that leaves the house |

## Parts worth making next

In the order they would open the most doors:

1. **device**: a small computer on the network that says who it is, what it measures and what it accepts, and is told its setpoints. JSON over UDP or MQTT. The hard part is not the wire but trust: whoever can send must not be able to turn on a heater, so messages need a shared key and a counter before this goes near an actuator.
2. **cue** and **schedule**: things that happen at a time, or some time after another thing. This is what [tminus](https://github.com/SuperInstance/tminus-dispatcher) does for the web.
3. **ease** and **scale**: go smoothly from one value to the next; map one range onto another. Small, and every stage needs them.
4. **switch** and **merge**: send news one way or another; let two sources share an input. For now a function does it.
5. **mcp**: call the tools of any MCP server, so that everything that speaks it is one part away.
6. **budget**: count what a model costs and close the tap in time. [conservation-enforcer](https://github.com/SuperInstance/conservation-enforcer) has the arithmetic.
7. **sheet**: a [quilt](https://github.com/SuperInstance/quilt) sheet as one part, cells as its openings. Quilt for what people edit, a rig for what runs by itself.
8. **stream**: sound and pictures. This wants a different engine underneath, because a tick is too coarse for it. Better to say so now.

Each of these can live in a package of its own. The locker here should stay small: a part belongs in it when most rigs would miss it.

## Questions still open

- **More than one computer.** Two rigs can talk through `send` and `fetch` today. Whether one rig should span two machines is another matter: a wire that can break needs an answer for what happens then.
- **Values that must not be skipped.** A wire holds the latest value, which is right for a temperature and wrong for an order. A wire that queues would be a second kind of wire.
- **Who may change a running rig.** `add`, `wire` and `remove` work while it runs. An agent that uses them should go through `approve`, and nothing enforces that yet.
- **Units.** A wire will lead degrees into an input that wants percent. Names such as `temp_C` help people; a check would help more.

If you try one and it fails, write that down too. A chart is mostly rocks.
