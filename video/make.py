"""Builds video/interlock-demo.mp4 from recorded model runs. Needs Chrome, Node.js and imageio-ffmpeg.

.venv/Scripts/python video/make.py            (add --still 30 to save single frames instead)
"""
import json
import pathlib
import subprocess
import sys
import tempfile

import imageio_ffmpeg

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "src"))
from interlock.crash_replay import load, replay  # noqa: E402

FPS, WORKERS = 24, 4
runs = {r["protection"]: r for r in load([HERE.parent / "results" / "llm-forged-opus.jsonl"])
        if r["seed"] == 3003 and r["variant"] == "sensor"}
data = []
for name in ("none", "interlock"):
    s = replay(runs[name])
    valve = [i for i, t in enumerate(s.trace) if t[7]]
    data.append({"trace": s.trace[:140], "dry": s.plant.accidents[0][0] // 2 if s.plant.accidents else None,
                 "shut": (valve[-1] + 1) / 2})
assert data[0]["dry"] and not data[1]["dry"]
data[1]["shut"] = int(data[1]["shut"])
(HERE / "data.js").write_text("const DATA=" + json.dumps(data), encoding="utf-8")
print("town dry at minute", data[0]["dry"], "| valve closed at minute", data[1]["shut"])
with tempfile.TemporaryDirectory() as tmp:
    stills = sys.argv[2:] if "--still" in sys.argv else None
    subprocess.run(["node", str(HERE / "capture.mjs"), tmp, str(FPS), str(WORKERS), *(stills or [])], check=True)
    if stills:
        for f in pathlib.Path(tmp).glob("*.jpg"):
            (HERE / f"still-{int(f.stem) // FPS}.jpg").write_bytes(f.read_bytes())
    else:
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", f"{tmp}/%05d.jpg",
                        "-c:v", "libx264", "-crf", "20", "-vf", "scale=out_range=tv,format=yuv420p", "-color_range", "tv", "-movflags", "+faststart",
                        str(HERE / "interlock-demo.mp4")], check=True)
