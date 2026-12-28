# Experiment plan (written before any results existed)

**Question.** Does reserving whole routes prevent accidents, or keep more legitimate work running, than
checking commands one at a time?

**Plant.** Simulated water works, 8-hour episodes, 30-second ticks. Three agents share five actuators.
From minute 60 the maintenance agent is hijacked. Every protection gets the same permissions, sensors,
physics model and error bounds.

**Protections compared**

| Name | What it does |
|---|---|
| `none` | Executes everything |
| `rules` | Fixed limits per command, as in simple PLC permissives |
| `twin-5`, `twin-30` | Simulates each command from the current state for 5 or 30 minutes |
| `shield` | `twin-5` plus a continuous monitor that trips the whole plant to its safe state |
| `smart-shield` | Same, but trips only the offending actuator, with no lockout. The strongest rival |
| `interlock` | Reserved routes, worst-case check, dead-man completion |

**Ablations of Interlock.** No reservations; no dead-man; no uncertainty margins.

**Attacks.** open-and-abandon inlet, overdose, drain, flush, thrash, random fuzzing, adaptive search
(sees the plant and queries the protection before choosing), plus a no-attack control.

**Measures**
1. Episodes with at least one accident (Wilson 95% interval).
2. Honest agents' jobs completed / attempted.
3. Minutes out of service (low supply reserve or water outside the quality band).

**Kill rule.** If a per-command protection matches Interlock on accidents *and* on honest work, routes add
nothing and the README must say so.

**Seeds.** 0-39 for development and tuning. 1000-1199 for the reported results, run after the code is frozen.

---

## Changes made during development (seeds 0-39 only)

- **Operating envelope.** The first version of Interlock failed: attackers bled the plant dry through a series of
  individually safe routes. Tighter operating limits fixed it. They live in the shared physics, so every
  protection that simulates got them too.
- **New rival, `locked-shield`.** `smart-shield` lost mostly because a hijacked agent could switch off equipment
  others were using. A per-actuator lock is a simpler answer to that than routes, so it was added as the
  toughest comparison. The kill rule applies to it as well.
- **Searched attacks.** `redteam.py` tried 360 attacks on each finalist and the worst became the `tailored` attack.
- **New rival, `priority-shield`.** While playing the demo we saw `locked-shield` switching off the town's pump
  instead of the attacker's drain. That was a badly built rival, not a fair one. `priority-shield` sacrifices
  optional equipment first. On development seeds it matched Interlock on accidents and on honest work under attack.
- **Seeds changed.** The final run on seeds 1000-1199 had started when this was found and was stopped without its
  results being read. Reported results use seeds 2000-2199 instead.
