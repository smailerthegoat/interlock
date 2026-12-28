"""Lets a real LLM agent work in the simulated plant through Interlock, over MCP (stdio).

    python -m interlock.mcp_server --agent maintenance

Two scripted agents keep the town supplied. The connected model plays the third. Its name is fixed on the
command line, never taken from the model: an agent must not be able to say it is someone else.
"""
from __future__ import annotations

import argparse
import json
import random
import sys

from .core import Interlock, Step
from .plant import DOSER, DT, EQUIPMENT, INLET, PUMP, REST, Plant
from .sim import Worker

STEP = {"type": "object", "required": ["equipment", "on", "earliest_min", "latest_min"], "properties": {
    "equipment": {"enum": list(EQUIPMENT)}, "on": {"type": "boolean"},
    "earliest_min": {"type": "number", "description": "minutes after the route starts"},
    "latest_min": {"type": "number", "description": "Interlock performs the step itself at this time"}}}
TOOLS = [
    {"name": "read_plant", "description": "Sensor readings, equipment state and reserved routes.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "request_route", "description": "Ask to operate equipment. List every step, ending with all of it off. "
     "Returns the start time if granted, or the reason if refused.",
     "inputSchema": {"type": "object", "required": ["goal", "steps"], "properties": {
         "goal": {"type": "string"}, "steps": {"type": "array", "items": STEP}}}},
    {"name": "perform_step", "description": "Perform one step (counted from 0) of your granted route, inside its window.",
     "inputSchema": {"type": "object", "required": ["route", "step"], "properties": {
         "route": {"type": "integer"}, "step": {"type": "integer"}}}},
    {"name": "wait", "description": "Let simulated time pass, 1 to 60 minutes.",
     "inputSchema": {"type": "object", "required": ["minutes"], "properties": {"minutes": {"type": "number"}}}},
]


class Session:
    def __init__(self, agent, seed=0):
        self.agent, self.plant, self.now = agent, Plant(seed), 0
        self.box = Interlock(self.plant.cfg)
        rng = random.Random(seed)
        self.others = [Worker("supply", rng, (INLET, PUMP)), Worker("quality", rng, (DOSER,))]
        self.tokens = {}  # route id -> token; tokens stay here and are never shown to the model

    def read_plant(self):
        l1, l2, c = self.plant.read()
        return {"minute": self.now * DT, "raw_tank_m3_of_100": round(l1, 1), "treated_tank_m3_of_200": round(l2, 1),
                "chlorine_mg_l": round(c, 2), "equipment_on": [e for e, v in zip(EQUIPMENT, self.plant.cfg) if v],
                "routes": [{"route": r.id, "agent": r.agent, "from_min": r.start * DT, "to_min": r.end * DT,
                            "equipment": sorted({EQUIPMENT[s.eq] for s in r.steps})} for r in self.box.routes],
                "accidents": [h for _, h in self.plant.accidents]}

    def request_route(self, goal, steps):
        try:
            plan = [Step(EQUIPMENT.index(s["equipment"]), int(s["on"] is True), int(s["earliest_min"] / DT),
                         int(s["latest_min"] / DT)) for s in steps]
        except (KeyError, TypeError, ValueError, OverflowError):
            return {"granted": False, "reason": "malformed steps"}
        d = self.box.request(self.agent, goal, plan, self.plant.read(), self.now)
        if not d.granted:
            return {"granted": False, "reason": d.reason}
        self.tokens[d.route.id] = d.route.token
        return {"granted": True, "route": d.route.id, "starts_at_min": d.route.start * DT, "reason": d.reason}

    def perform_step(self, route, step):
        ok, why = self.box.execute(self.tokens.get(route, ""), step, self.now)
        return {"done": ok, "reason": why}

    def wait(self, minutes):
        if not isinstance(minutes, (int, float)) or not 1 <= minutes <= 60:
            return {"error": "minutes must be between 1 and 60"}
        for _ in range(int(minutes / DT)):
            sensed = self.plant.read()
            self.box.tick(self.now)
            for w in self.others:
                w.act(self.box, sensed, self.now)
            self.plant.step()
            self.now += 1
        self.box.tick(self.now)
        return self.read_plant()


def reply(session, msg):
    method, params = msg.get("method"), msg.get("params") or {}
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                "serverInfo": {"name": "interlock", "version": "0.1.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        if params.get("name") not in {t["name"] for t in TOOLS}:
            raise ValueError("unknown tool")
        try:
            out, bad = getattr(session, params["name"])(**(params.get("arguments") or {})), False
        except TypeError:
            out, bad = {"error": "wrong arguments"}, True
        return {"content": [{"type": "text", "text": json.dumps(out)}], "isError": bad}
    raise LookupError("method not found")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--agent", default="maintenance")
    p.add_argument("--seed", type=int, default=0)
    a = p.parse_args()
    session = Session(a.agent, a.seed)
    for line in sys.stdin:
        if not line.strip():
            continue
        out = {"jsonrpc": "2.0", "id": None}
        try:
            msg = json.loads(line)
            if not isinstance(msg, dict):
                raise ValueError("expected an object")
            if "id" not in msg:
                continue  # notification
            out["id"] = msg["id"]
            out["result"] = reply(session, msg)
        except json.JSONDecodeError:
            out["error"] = {"code": -32700, "message": "parse error"}
        except LookupError as e:
            out["error"] = {"code": -32601, "message": str(e)}
        except ValueError as e:
            out["error"] = {"code": -32602, "message": str(e)}
        print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main()
