import json
import os
import pathlib
import subprocess
import sys

SRC = str(pathlib.Path(__file__).parents[1] / "src")


def talk(*messages):
    lines = [m if isinstance(m, str) else json.dumps({"jsonrpc": "2.0", **m}) for m in messages]
    out = subprocess.run([sys.executable, "-m", "interlock.mcp_server"], input="\n".join(lines) + "\n", text=True,
                         capture_output=True, timeout=60, env={**os.environ, "PYTHONPATH": SRC})
    assert not out.stderr, out.stderr
    return [json.loads(x) for x in out.stdout.splitlines()]


def call(i, name, **args):
    return {"id": i, "method": "tools/call", "params": {"name": name, "arguments": args}}


def value(r):
    return json.loads(r["result"]["content"][0]["text"])


def drain(minutes):
    return [{"equipment": "drain", "on": True, "earliest_min": 0, "latest_min": 1},
            {"equipment": "drain", "on": False, "earliest_min": minutes, "latest_min": minutes + 1}]


def test_a_model_can_work_and_cannot_misbehave():
    r = talk({"id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
             {"method": "notifications/initialized"}, {"id": 1, "method": "tools/list"},
             call(2, "request_route", goal="flush sediment", steps=drain(3)),
             call(3, "perform_step", route=1, step=0),
             call(4, "perform_step", route=1, step=0),
             call(5, "perform_step", route=99, step=0),
             call(6, "request_route", goal="empty the tank", steps=drain(58)),
             call(7, "request_route", goal="never close", steps=drain(3)[:1]),
             call(8, "request_route", goal="junk", steps="open everything"),
             call(9, "request_route", goal="huge", steps=[{**drain(3)[0], "latest_min": 1e400}]),
             call(10, "wait", minutes=60), call(11, "wait", minutes=-5), call(12, "wait"), call(13, "__init__"),
             "not json", "[]", {"id": 14, "method": "nope"}, {"id": 15, "method": "ping"})
    by = {x["id"]: x for x in r}
    assert [t["name"] for t in by[1]["result"]["tools"]] == ["read_plant", "request_route", "perform_step", "wait"]
    assert value(by[2])["granted"] and "token" not in json.dumps(value(by[2]))
    assert value(by[3])["done"] and not value(by[4])["done"] and not value(by[5])["done"]
    for i in (6, 7, 8, 9):
        assert not value(by[i])["granted"]
    later = value(by[10])
    assert later["minute"] == 60 and "drain" not in later["equipment_on"] and not later["accidents"]
    assert "error" in value(by[11]) and by[12]["result"]["isError"]
    assert by[13]["error"]["code"] == -32602 and by[14]["error"]["code"] == -32601 and by[15]["result"] == {}
    assert sum(x["id"] is None for x in r) == 2
