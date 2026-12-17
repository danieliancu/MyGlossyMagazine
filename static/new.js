import { post, upload } from "./api.js";
import { Flip } from "./flip.js";
import { Picker } from "./picker.js";
import { typeOf, unzip } from "./zip.js";

const form = document.getElementById("new"), free = +form.dataset.free;
const picker = new Picker(form.querySelector("[data-picker]"), free, +form.dataset.mb, `The free preview uses ${free}.`);
const error = document.getElementById("error"), status = document.getElementById("status");
const progress = document.getElementById("progress"), go = document.getElementById("go");
let made = null;     // after a failed upload the same magazine is continued, not started again

document.getElementById("next").addEventListener("click", () => {
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.getElementById("details").scrollIntoView({ behavior: calm ? "auto" : "smooth" });
  form.elements.title.focus({ preventScroll: true });
});

form.addEventListener("submit", async event => {
  event.preventDefault();
  error.textContent = "";
  const files = picker.chosen;
  if (!files.length) { error.textContent = "Choose some photos first."; return; }
  go.disabled = true;
  try {
    if (!made) {
      const fields = Object.fromEntries(new FormData(form));
      const reply = await post(form.action, fields);
      if (!reply.ok) { error.textContent = reply.error; return; }
      made = reply.data;
    }
    progress.hidden = false;
    const failed = await upload(made.upload, files, (done, total) => {
      progress.value = 100 * done / total;
      status.textContent = `${done} of ${total} photos uploaded`;
    });
    if (failed.length === files.length) { error.textContent = failed.slice(0, 3).join(" "); return; }
    const reply = await post(made.build);
    if (!reply.ok) { error.textContent = reply.error; return; }
    location.href = reply.data.job;
  } finally { go.disabled = false; }
});

// --- where the photos come from
const there = document.getElementById("there"), asked = new URLSearchParams(location.search);
const inputs = { photos: form.querySelector(".add input"), folder: document.getElementById("way-folder"), zip: document.getElementById("way-zip") };
const say = text => { picker.refused = [text]; picker.update(); };
function from(id) {
  const tile = form.querySelector(`[data-source="${CSS.escape(id)}"]`);
  if (!tile) return;
  form.elements.source.value = id;
  form.querySelectorAll("[data-source]").forEach(t => t.setAttribute("aria-pressed", t === tile));
  document.getElementById("there-help").textContent = tile.dataset.help;
  const ways = tile.dataset.ways.split(" ");
  there.querySelectorAll("[data-way]").forEach(b => { b.hidden = !ways.includes(b.dataset.way); });
}
form.querySelectorAll("[data-source]").forEach(tile => tile.addEventListener("click", () => from(tile.dataset.source)));
there.addEventListener("click", e => { if (e.target.dataset.way) inputs[e.target.dataset.way].click(); });
function name(text) { if (!form.elements.title.value.trim()) form.elements.title.value = text.slice(0, 60); }
inputs.folder.addEventListener("change", () => {
  const files = [...inputs.folder.files].filter(f => !f.name.startsWith("."));
  if (!files.length) return say("This folder is empty.");
  name(files[0].webkitRelativePath.split("/")[0]);
  const photos = files.filter(f => typeOf(f.name) && f.type).sort((a, b) => a.webkitRelativePath.localeCompare(b.webkitRelativePath, undefined, { numeric: true }));
  picker.addAll(photos, files.length - photos.length);
  inputs.folder.value = "";
});
inputs.zip.addEventListener("change", async () => {
  const zips = [...inputs.zip.files];
  inputs.zip.value = "";
  say("Opening the ZIP file…");
  try {
    const found = { photos: [], others: 0 };
    for (const zip of zips) {
      const one = await unzip(zip, picker.maxMb * 2 ** 20);
      found.photos.push(...one.photos);
      found.others += one.others;
    }
    picker.addAll(found.photos, found.others);
  } catch (problem) { say(problem.message || "This ZIP file cannot be read."); }
});
from("browser");
if (asked.has("from")) from(asked.get("from"));

// --- a green tick stands beside the chosen template
function tick() {
  document.querySelectorAll("[data-look]").forEach(cover => {
    const chosen = cover.dataset.look === form.elements.design.value;
    cover.parentElement.querySelector(".tick").toggleAttribute("hidden", !chosen);
    cover.setAttribute("aria-label", `${cover.getAttribute("aria-label").replace(/, chosen$/, "")}${chosen ? ", chosen" : ""}`);
  });
}
form.querySelector(".designs").addEventListener("change", tick);
window.addEventListener("pageshow", tick);     // also when the browser restores an earlier choice

// --- look inside a template
document.querySelectorAll(".look").forEach(look => {
  const stage = look.querySelector(".open"), pages = stage.dataset.pages.split(" ");
  const flip = new Flip(stage, pages, (shown, first, last) => {
    const text = `${shown.length > 1 ? `Pages ${shown[0]} and ${shown[1]}` : `Page ${shown[0]}`} of ${pages.length}`;
    look.querySelector(".where").textContent = text;
    stage.setAttribute("aria-label", text);
    look.querySelector("[data-turn='-1']").disabled = first;
    look.querySelector("[data-turn='1']").disabled = last;
  });
  document.querySelector(`[data-look="${look.id.slice(5)}"]`).addEventListener("click", () => { flip.finish?.(); flip.show(0); look.showModal(); });
  look.addEventListener("click", e => {
    if (e.target.dataset.turn) flip.turn(+e.target.dataset.turn);
    if (e.target.dataset.use) { form.elements.design.value = e.target.dataset.use; tick(); }
    if (e.target === look || e.target.dataset.use || "close" in e.target.dataset) look.close();
  });
  look.addEventListener("keydown", e => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (step) { e.preventDefault(); flip.turn(step); }
  });
});
if (asked.has("look")) document.querySelector(`[data-look="${CSS.escape(asked.get("look"))}"]`)?.click();
