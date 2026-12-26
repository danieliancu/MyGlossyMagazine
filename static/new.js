import { post } from "./api.js";
import { draw } from "./cover.js";
import { Flip } from "./flip.js";
import { Picker, touch } from "./picker.js";
import { Sending } from "./sending.js";
import { typeOf, unzip } from "./zip.js";

const form = document.getElementById("new"), most = +form.dataset.most;
const picker = new Picker(form.querySelector("[data-picker]"), most, +form.dataset.mb, `A magazine has room for ${most}.`, +form.dataset.px);
const error = document.getElementById("error"), status = document.getElementById("status");
const progress = document.getElementById("progress"), go = document.getElementById("go");
const stay = document.getElementById("stay");
let busy = false;
let made = null, sending = null;     // after a failed upload the same magazine is continued, not started again

form.addEventListener("submit", async event => {
  event.preventDefault();
  error.textContent = "";
  busy = go.disabled = true;
  try {
    await picker.drawing;                          // until then it is not known which photos are too small
    const files = picker.chosen;
    if (files.length < fewest()) return;
    if (!made) {
      const reply = await post(form.action, Object.fromEntries(new FormData(form)));
      if (!reply.ok) { error.textContent = reply.error; return; }
      made = reply.data;
      sending = new Sending(made.upload, document.getElementById("toasts"));
    }
    progress.hidden = stay.hidden = false;
    const on = await sending.send(picker.chosen, fewest(), (done, total) => {
      progress.value = 100 * done / total;
      status.textContent = `Uploading your photos... ${done} of ${total}`;
    });
    if (!on) { status.textContent = ""; progress.hidden = true; return; }
    const originals = await import(document.body.dataset.later);
    while (originals.unkept()) {                   // this browser cannot keep them for the next page, so they go from here
      status.textContent = `Saving your original photos... ${originals.unkept()} to go`;
      await new Promise(done => setTimeout(done, 500));
    }
    stay.hidden = true;
    location.href = made.make;                     // the edition, the words and the cover are chosen there
  } finally { busy = false; stay.hidden = true; ready(); }
});
addEventListener("beforeunload", e => { if (!stay.hidden) e.preventDefault(); });      // the browser asks before the upload is lost

// --- the chosen magazine can be leafed through. Open it is twice as wide, so it moves aside, away from the form.
let sample = "";                                  // the cover as it was chosen, with its own title
const front = document.getElementById("front"), inside = JSON.parse(document.getElementById("inside").textContent);
const beside = matchMedia("(min-width: 801px)"), leaves = document.querySelectorAll(".leafing [data-turn]");
const flip = new Flip(front, [], (shown, first, last) => {
  front.setAttribute("aria-label", `${document.getElementById("chosen").textContent}, ${shown.length > 1 ? `pages ${shown[0]} and ${shown[1]}` : `page ${shown[0]}`} of ${flip.pages.length}`);
  leaves[0].disabled = first;
  leaves[1].disabled = last;
});
const centre = flip.centre.bind(flip);
flip.centre = at => { centre(at); aside(at); };
function aside(at) {
  if (!beside.matches || !flip.sides(at).every(Boolean)) { front.style.transform = ""; return; }
  const wide = front.offsetWidth, figure = front.parentElement.getBoundingClientRect(), middle = figure.left + figure.width / 2;
  const left = document.querySelector(".naming").getBoundingClientRect().right + 32, right = document.documentElement.clientWidth - 24;
  const scale = Math.min(1, (right - left) / wide), half = wide * scale / 2;
  front.style.transform = `translateX(${Math.min(Math.max(middle, left + half), right - half) - middle}px) scale(${scale})`;
}
function fill(design, cover) {
  flip.finish?.();
  sample = cover;
  flip.pages = [cover, ...inside[design]];
  flip.show(0);
  name_();
  ready();
}
// The title appears on the cover while it is typed. The newest one wins, and the page changes only when it is drawn.
const typed = form.elements.title; let own = typed.defaultValue;      // the title the chosen magazine comes with
const blanks = {}, sheet = document.createElement("canvas");
let writing = 0;
async function name_() {
  const turn = ++writing, design = form.elements.design.value, title = typed.value.trim();
  let cover = sample;
  if (title && title !== own) {                    // its own title already stands on the cover
    const blank = blanks[sample] ??= Object.assign(new Image(), { src: sample.replace(/([^/]+)$/, "blank/$1") });   // the same photo, without its title
    await blank.decode().catch(() => {});
    if (turn !== writing) return;
    await draw(sheet, blank, title, design, form.elements.look.value, new URL(sample, location.href).pathname.replace(/^.*?\/(covers\/)/, "$1"));
    cover = sheet.toDataURL("image/jpeg", .9);
    await Object.assign(new Image(), { src: cover }).decode().catch(() => {});
    if (turn !== writing) return;
  }
  flip.pages[0] = cover;
  if (flip.at === 0 && !flip.finish) flip.show(0);
}
typed.addEventListener("focus", () => { if (typed.value === own) typed.select(); });      // typing replaces it
typed.addEventListener("input", () => {
  if (flip.at) { flip.finish?.(); flip.show(0); }
  name_();
});
leaves.forEach(b => b.addEventListener("click", () => flip.turn(+b.dataset.turn)));
document.getElementById("continue").addEventListener("click", () => {
  if (typed.reportValidity()) document.getElementById("photos").scrollIntoView({ behavior: calm(), block: "start" });
});
addEventListener("resize", () => aside(flip.at));
queueMicrotask(() => fill(form.elements.design.value, front.dataset.cover));

const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";

// --- where the photos come from
const there = document.getElementById("there"), asked = new URLSearchParams(location.search);
const inputs = { folder: document.getElementById("way-folder"), zip: document.getElementById("way-zip") };
const say = text => { picker.refused = [text]; picker.update(); };
function from(id) {
  if (touch) id = "browser";                       // a phone has only its gallery
  const tile = form.querySelector(`[data-source="${CSS.escape(id)}"]`);
  if (!tile) return;
  form.elements.source.value = id;
  form.querySelector("[data-picker]").dataset.from = id;      // only the browser has the white area to drop photos in
  document.getElementById("there-note").textContent = "";
  form.querySelectorAll("[data-source]").forEach(t => t.setAttribute("aria-pressed", t === tile));
  document.getElementById("there-help").textContent = tile.dataset.help;
  const ways = tile.dataset.ways.split(" ");
  there.querySelectorAll("[data-way]").forEach(b => { b.hidden = !ways.includes(b.dataset.way); });
}
form.querySelectorAll("[data-source]").forEach(tile => tile.addEventListener("click", () => from(tile.dataset.source)));
there.addEventListener("click", e => { if (e.target.dataset.way) {
  if (e.target.dataset.way === "connect") document.getElementById("there-note").textContent = "Connecting to Facebook does not work yet. Please use the ZIP file for now.";
  else inputs[e.target.dataset.way].click();
} });
function name(text) { if (!form.elements.title.value.trim()) form.elements.title.value = text.slice(0, typed.maxLength).trim(); }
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
  say("Opening the ZIP file...");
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

// --- enough photos: without them there is nothing to make. The fewest of any edition; which edition comes next.
const least = JSON.parse(document.getElementById("least").textContent), first = document.getElementById("first");
const fewest = () => Math.min(...Object.values(least[form.elements.look.value]));      // the look's own least
let noted = "";
function note(text) {                             // also in the black message at the foot of the window: one, and only when it says something new
  if (text === noted) return;
  noted = text;
  document.getElementById("missing")?.remove();
  if (!text) return;
  const toast = Object.assign(document.createElement("div"), { className: "toast", id: "missing" });
  const shut = Object.assign(document.createElement("button"), { type: "button", className: "shut", title: "Close", ariaLabel: "Close", textContent: "×" });
  toast.append(Object.assign(document.createElement("p"), { textContent: text }), shut);
  document.getElementById("toasts").append(toast);
}
let loading = false, watched = null;              // photos still being read: Continue waits for all of them
const said = document.getElementById("go-said"), waiting = said.textContent;
function ready() {
  const n = picker.chosen.length, missing = fewest() - n, drawing = picker.drawing;
  if (n && drawing !== watched) {                  // a new batch is being read: wait for its end, or for the next one's
    watched = drawing;
    loading = true;
    drawing.finally(() => { if (picker.drawing === drawing) loading = false; ready(); });
  }
  first.hidden = missing <= 0;
  if (missing > 0) first.textContent = n ? `A magazine needs at least ${fewest()} photos. Add ${missing} more.` : `Add at least ${fewest()} photos.`;
  const twice = picker.same ? `${picker.same} of your photos ${picker.same === 1 ? "is the same picture as another one" : "are the same pictures as others"}: we keep each picture once.` : "";
  note([twice, n && missing > 0 ? first.textContent : ""].filter(Boolean).join(" "));
  go.disabled = missing > 0 || busy || loading;
  go.title = missing > 0 ? "Add your photos first" : loading ? "Your photos are still loading" : "";
  if (!busy) said.textContent = loading ? `Loading your photos… Continue works once all ${n} are loaded.` : waiting;
}
picker.changed = ready;
ready();
if (asked.has("from")) from(asked.get("from"));
