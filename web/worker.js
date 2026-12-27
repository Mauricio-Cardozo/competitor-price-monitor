import { loadPyodide } from "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs";

let ready;

async function start() {
  const py = await loadPyodide();
  for (const file of ["track.py", "bridge.py"]) {
    const response = await fetch(file, { cache: "no-cache" });
    if (!response.ok) throw new Error(`Could not load ${file}`);
    py.FS.writeFile(file, await response.text());
  }
  py.runPython("import sys; sys.path.insert(0, '.'); import bridge");
  return py;
}

self.onmessage = async ({ data: { id, before, after } }) => {
  let py;
  try {
    py = await (ready ??= start());
  } catch (error) {
    ready = undefined;
    return self.postMessage({ id, unavailable: true, detail: String(error.message ?? error) });
  }
  try {
    self.postMessage({ id, step: "Comparing prices." });
    py.FS.writeFile("/tmp/before.csv", new Uint8Array(before));
    py.FS.writeFile("/tmp/after.csv", new Uint8Array(after));
    const json = py.globals.get("bridge").process_json("/tmp/before.csv", "/tmp/after.csv");
    self.postMessage({ id, result: JSON.parse(json) });
  } catch (error) {
    const message = String(error.message ?? error);
    const readable = message.match(/ValueError: (.+)\s*$/);
    self.postMessage({ id, error: readable ? readable[1] : "", detail: message });
  }
};
