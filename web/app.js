const MAX_MB = 10;
const MAX_LINES = 200;
const UNAVAILABLE = "The tool didn’t load. Check your connection and choose the files again.";
const $ = (id) => document.getElementById(id);

let worker;
let job = 0;
let csvUrl;
let current;
const files = {};

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const money = (value) => value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function status(text, kind = "") {
  $("status").textContent = text;
  $("status").className = kind;
  $("sheet").setAttribute("aria-busy", String(kind === "busy"));
  $("download").hidden = kind !== "";
  if (kind) $("notes").replaceChildren();
  if (kind) $("status").scrollIntoView({ block: "nearest" });
}

function changeCell(line) {
  const td = el("td");
  if (line.change === "new") td.append(el("span", "New", "tag new"));
  else if (line.change === "gone") td.append(el("span", "No longer listed", "tag gone"));
  else {
    const down = line.change === "drop";
    const percent = line.percent === null ? "" : ` ${Math.abs(line.percent).toFixed(1)}%`;
    const tag = el("span", `${down ? "↓" : "↑"}${percent}`, `tag ${line.change}`);
    tag.setAttribute("aria-label", `${down ? "Down" : "Up"}${percent}`);
    td.append(tag);
  }
  return td;
}

function row(line, manyStores) {
  const tr = el("tr");
  const product = el("td", line.product);
  const notes = [];
  if (line.variants > 1) notes.push(plural(line.variants, "variant"));
  if (manyStores) notes.push(line.store);
  if (notes.length) product.append(el("span", notes.join(" · "), "detail"));
  const price = (value) => el("td", value === null ? "–" : money(value), "price");
  tr.append(product, price(line.before), price(line.now), changeCell(line));
  return tr;
}

function sentence(lines) {
  const count = (kind) => lines.filter((line) => line.change === kind).length;
  const parts = [
    [count("drop"), (n) => plural(n, "price drop")],
    [count("increase"), (n) => plural(n, "increase")],
    [count("new"), (n) => `${n} new`],
    [count("gone"), (n) => `${n} no longer listed`],
  ].filter(([n]) => n).map(([n, text]) => text(n));
  return parts.length ? `${parts.join(", ")}.` : "";
}

function render() {
  const { result, name } = current;
  const threshold = $("threshold").value;
  const { lines, csv } = result.views[threshold];
  const notes = [...result.warnings];
  if (result.swapped) notes.unshift("The earlier file was the newer one, so they were compared the other way round");
  if (lines.length > MAX_LINES) notes.push(`Showing the first ${MAX_LINES} of ${lines.length} changes; the CSV has them all`);

  status(
    sentence(lines) ||
      (threshold === "0"
        ? `Nothing changed in ${plural(result.compared, "product")}.`
        : `No price changed by ${threshold}% or more.`),
  );
  $("notes").replaceChildren(...notes.map((text) => el("li", `${text}.`)));
  $("changes").tBodies[0].replaceChildren(
    ...lines.slice(0, MAX_LINES).map((line) => row(line, result.stores.length > 1)),
  );
  $("sheet").hidden = !lines.length;
  $("source").textContent = `${name}, ${plural(result.compared, "product")} checked`;

  URL.revokeObjectURL(csvUrl);
  csvUrl = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  $("download").hidden = !lines.length;
  $("download").href = csvUrl;
}

function show(result, name) {
  current = { result, name };
  render();
}

const reveal = () => $("result").scrollIntoView({ block: "start" });

async function run() {
  const id = ++job;
  const [before, after] = await Promise.all([files.before.arrayBuffer(), files.after.arrayBuffer()]);
  if (id !== job) return;
  worker ??= new Worker("worker.js", { type: "module" });
  worker.onmessage = ({ data }) => {
    if (data.id !== job) return;
    if (data.step) return status(data.step, "busy");
    if (data.result) {
      show(data.result, data.result.stores.filter(Boolean).join(", ") || files.after.name);
      return reveal();
    }
    console.error(data.detail);
    $("sheet").hidden = true;
    if (data.unavailable) return status(UNAVAILABLE, "error");
    status(
      data.error ? `${data.error}.` : "Couldn’t read those files. Check that both are CSVs with name and price columns.",
      "error",
    );
  };
  worker.onerror = () => {
    worker = undefined;
    status(UNAVAILABLE, "error");
  };
  status("Loading the tool. The first comparison takes a few seconds longer.", "busy");
  worker.postMessage({ id, before, after }, [before, after]);
}

function choose(slot, file) {
  if (!file) return;
  if (!/\.csv$/i.test(file.name)) return status("Choose a CSV file.", "error");
  if (file.size > MAX_MB * 1024 * 1024) return status(`This demo accepts files up to ${MAX_MB} MB.`, "error");
  files[slot] = file;
  $(`${slot}-name`).textContent = file.name;
  $(slot).closest(".slot").classList.add("ready");
  if (files.before && files.after) return run();
  $("next").textContent = `Now add the ${slot === "before" ? "later" : "earlier"} snapshot.`;
}

for (const slot of ["before", "after"]) {
  const box = $(slot).closest(".slot");
  $(slot).addEventListener("change", (event) => {
    choose(slot, event.target.files[0]);
    event.target.value = "";
  });
  box.addEventListener("dragover", () => box.classList.add("over"));
  box.addEventListener("dragleave", () => box.classList.remove("over"));
  box.addEventListener("drop", (event) => {
    box.classList.remove("over");
    choose(slot, event.dataTransfer.files[0]);
  });
}
// A file dropped outside the boxes must not replace the page
for (const type of ["dragover", "drop"]) addEventListener(type, (event) => event.preventDefault());

$("threshold").addEventListener("change", () => {
  if (current && !$("status").className) render();
});

const sampleJob = job;
const response = await fetch("samples/report.json");
const sample = await response.json();
if (job === sampleJob) show(sample, "Sample store");
