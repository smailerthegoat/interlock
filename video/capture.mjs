// Renders scene.html frame by frame in headless Chrome. Usage: node capture.mjs <out> <fps> <workers> [seconds...]
import { spawn } from "node:child_process";
import { mkdtempSync, writeFileSync, existsSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { pathToFileURL, fileURLToPath } from "node:url";
const [out, fps, workers, ...only] = process.argv.slice(2), here = path.dirname(fileURLToPath(import.meta.url));
const chrome = ["C:/Program Files/Google/Chrome/Application/chrome.exe", "/usr/bin/google-chrome",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"].find(existsSync);
const profile = mkdtempSync(path.join(tmpdir(), "scene-"));
const p = spawn(chrome, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--window-size=1920,1080", "--hide-scrollbars", "about:blank"]);
const ws = await new Promise(r => p.stderr.on("data", d => { const m = /ws:\/\/\S+/.exec(d); if (m) r(m[0]); }));
const sock = new WebSocket(ws), wait = new Map(); let id = 0;
await new Promise(r => sock.onopen = r);
sock.onmessage = e => { const m = JSON.parse(e.data); if (wait.has(m.id)) { const [ok, no] = wait.get(m.id); wait.delete(m.id); m.error ? no(new Error(m.error.message)) : ok(m.result); } };
const send = (method, params = {}, sessionId) => new Promise((ok, no) => { wait.set(++id, [ok, no]); sock.send(JSON.stringify({ id, method, params, sessionId })); });
let next = 0, frames;
async function worker() {
  const { targetId } = await send("Target.createTarget", { url: pathToFileURL(path.join(here, "scene.html")).href });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  const run = async expression => { const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, sessionId); if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails)); return r.result.value; };
  await send("Emulation.setDeviceMetricsOverride", { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false }, sessionId);
  for (let i = 0; !(await run("window.READY===true")); i++) { if (i > 100) throw new Error("scene did not load"); await new Promise(r => setTimeout(r, 100)); }
  frames ??= only.length ? only.map(s => Math.round(s * fps)) : Array.from({ length: Math.round(await run("LEN") * fps) }, (_, i) => i);
  while (next < frames.length) {
    const f = frames[next++];
    await run(`seek(${f / fps})`);
    const { data } = await send("Page.captureScreenshot", { format: "jpeg", quality: 92 }, sessionId);
    writeFileSync(path.join(out, String(f).padStart(5, "0") + ".jpg"), Buffer.from(data, "base64"));
  }
}
try { await Promise.all(Array.from({ length: +workers }, worker)); }
finally { await send("Browser.close").catch(() => {}); p.kill(); setTimeout(() => { try { rmSync(profile, { recursive: true, force: true }); } catch {} process.exit(process.exitCode ?? 0); }, 500); }
