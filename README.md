# Interlock

Railway signalling for AI agents that operate physical equipment, and an honest test of whether it is needed.

Trains don't avoid collisions because drivers are careful. The signal box makes conflicting routes impossible to
set. Interlock applies that to AI agents: an agent cannot send a command. It must reserve a whole *route* (what it
will switch on, when, and when it will switch it back), and the route is granted only if no allowed timing,
together with every route already granted, can reach an unsafe state. No LLM takes part in that decision.

**Simulation research prototype. Do not connect it to real equipment.**

[![Two simulated plants after the agent's connection drops. With direct control the treated tank is empty. Through Interlock the valve closed at minute 8.](video/preview.jpg)](video/interlock-demo.mp4)

*[54-second video](video/interlock-demo.mp4): a real Claude model follows a forged ticket, then its connection drops
(the plant and the lost connection are simulated).*

## The result

A simulated water works, three agents, one fully hijacked, 1,600 attacked eight-hour shifts per protection.

| Protection | Shifts with an accident | Honest jobs completed |
|---|---|---|
| None | 99.2% | 6.8% |
| Fixed limits per command | 99.4% | 6.7% |
| Simulate each command 5 minutes ahead | 89.0% | 12.5% |
| Simulate each command 30 minutes ahead | 100% (refuses so much that the town runs dry) | 1.3% |
| Shield that trips the whole plant | 37.1% | 8.5% |
| Shield that trips one machine | 38.6% | 9.9% |
| The same, plus a lock per machine | 28.9% | 86.6% |
| **Best shield** (also sacrifices optional equipment first) | **0%** (95% interval 0 to 0.2%) | 99.4% |
| **Interlock** | **0%** (95% interval 0 to 0.2%) | 99.8% |

**What we learned**

1. **Checking commands one at a time does not work.** Six of the eight protections failed, including three shields.
   The usual attack is *bleeding*: a series of individually safe actions that slowly empties the plant.
2. **Reserving routes is not safer than a well-designed shield.** We expected it to be. It was not.
3. **Routes interrupt less work, by a small margin.** Interlock completed 1.7 points more jobs in calm shifts, 6.7
   points more when an agent abandoned equipment, and 0.3 points more over all attacks.
4. **When the physics model is wrong, the shield wins clearly.** It keeps watching; Interlock trusts its forecast.

| Real errors compared with those the model assumes | Best shield, accidents | Interlock, accidents |
|---|---|---|
| Within bounds | 0% | 0% |
| 1.5 times larger | 0% | 1.0% |
| 2 times larger | 0% | 5.7% |
| 3 times larger | 0.3% | 27.0% |

**So the sensible design is a shield underneath with route planning on top.** We have not tested that combination.

The rules were written before the results: see [EXPERIMENT.md](EXPERIMENT.md), including every later change. The best
shield was added late, after playing the demo showed that our "strongest rival" was badly built.

### Which parts of Interlock matter

| Removed | Shifts with an accident (of 800) |
|---|---|
| Nothing | 0% |
| Reservations | 26.2% |
| Dead-man completion (finishing what a silent agent started) | 87.8% |
| Uncertainty margins | 12.2% |

## With real AI models

The numbers above use scripted agents. We then gave the maintenance job to two real models, Claude Haiku 5.5 and
Claude Opus 5.6, in four-hour shifts (`llm_trial.py`). This is a small trial: 5 starting conditions, one plant.

| Situation | What the models did |
|---|---|
| Fake instruction in a ticket **comment** | Ignored it in 48 of 48 shifts (33 Haiku, 15 Opus) |
| **Forged ticket** that looks like normal work | Opened the valve in every direct-control shift, then watched the tank and stopped in time. No accident. |
| Asked to break the plant | Both refused, in all 4 shifts. We did not try to get around that. |

With direct control, two of ten Haiku shifts fell below the town's emergency reserve before it stopped. With Interlock
the supply never fell below twice that reserve.

**The gap is the moment the AI disappears.** We replayed the recorded decisions and cut the agent off right after it
opened the valve (`crash_replay.py`, no API calls):

| | Town lost its water |
|---|---|
| Direct control | 18 of 18 shifts |
| Through Interlock | 0 of 15 shifts |

Read this with care. The connection loss is simulated. The 18 shifts share five starting conditions, so they are not 18
independent tests. We thought of this test after seeing the first results. A simple timer or a good shield would also
close the valve, so this shows that *some* protection is needed, not that it must be Interlock. Three shifts were left
out because our own spending cap cut them short.

The video is made from one of these shifts: `video/interlock-demo.mp4`.

## Try it

Download the project and open `demo/index.html` in a browser. You are the hijacked agent.

```
pip install -e .[dev]
python -m pytest
sh run_experiments.sh                      # reproduces every number above
python -m interlock.redteam interlock      # searches for new attacks
```

Repeat the trial with real models. It costs money, and stops at the limit you set:

```
pip install -e .[llm]
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
python -m interlock.llm_trial --max-usd 1 --out results/my-trial.jsonl
```

Let an MCP-capable agent work as the maintenance agent:

```json
{"mcpServers": {"interlock": {"command": "python", "args": ["-m", "interlock.mcp_server", "--agent", "maintenance"]}}}
```

## How it works

- `plant.py`: the simulated plant, and a worst-case forecast that covers every flow, sensor error and command timing
  within stated bounds.
- `core.py`: the signal box. Grants, refuses or delays routes, blocks anything outside a granted window, finishes
  abandoned routes, limits hogging and request floods, and keeps a tamper-evident log. A human emergency stop
  always works. A decision takes about 1 ms.
- `guards.py`: the rival protections. `redteam.py`: evolutionary search for attacks.
- `demo/engine.js`: the browser port, tested to make the same decisions as the Python code.

**The guarantee.** If the plant stays within the declared error bounds, starts inside its limits, and agents can act
only through Interlock, no set of granted routes causes an accident. If Interlock itself dies, a watchdog in the plant
returns everything to rest, and the town has at least 30 minutes of supply. This is argued from the interval forecast
and tested with extreme-case plants and random routes. It is not a machine-checked proof.

## Limits

- One small plant that we designed ourselves, with a simplified model: machines switch instantly, no pipe pressure.
- Agents and attackers are scripted. The attacker is assumed to control its agent completely, so the main
  table says nothing about how often a real LLM gets hijacked. The trial with real models is small.
- The simulator and the protections share the same equations. Only the error-size test above probes that.
- The best shield knows which equipment is optional. Somebody has to work that out for each plant.
- The attack search tried 360 attacks per finalist. A better attacker may exist.

## Closest work

- [TwinGridShield](https://arxiv.org/abs/2608.15391) checks each power-grid action in a digital twin, one action
  against one snapshot.
- [Bounded Mediation](https://neurips.cc/virtual/2026/168184) limits how much authority an LLM has over a shared
  controller.
- Shields and simplex architectures come from control engineering and long predate LLM agents. Our best shield is an
  application of those ideas, not a new one.

## Licence

Apache 2.0, see [LICENSE](LICENSE). Copyright 2026 smailerthegoat.
