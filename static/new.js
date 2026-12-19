import { post } from "./api.js";
import { chips } from "./chips.js";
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
      const fields = Object.fromEntries(new FormData(form));
      if (turned || !fields.product) fields.product = editions[0].value;       // the server makes it Premium, once it has seen the photos
      const reply = await post(form.action, fields);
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
    stay.hidden = true;
    const reply = await post(made.build);
    if (!reply.ok) { error.textContent = reply.error; return; }
    location.href = reply.data.job;
  } finally { busy = false; stay.hidden = true; ready(); }
});
addEventListener("beforeunload", e => { if (!stay.hidden) e.preventDefault(); });      // the browser asks before the upload is lost

// --- the chosen magazine can be leafed through. Open it is twice as wide, so it moves aside, away from the form.
let sample = "";                                  // the cover as it stands in the rows below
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
  preview();
  ready();                                         // another template can need more or fewer photos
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
    await draw(sheet, blank, title, design, form.elements.look.value);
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
  preview();
});
leaves.forEach(b => b.addEventListener("click", () => flip.turn(+b.dataset.turn)));
document.getElementById("continue").addEventListener("click", () => {
  if (typed.reportValidity()) document.getElementById("photos").scrollIntoView({ behavior: calm(), block: "start" });
});
addEventListener("resize", () => aside(flip.at));
queueMicrotask(() => fill(form.elements.design.value, front.dataset.cover));

// --- another cover, from the rows below the form; what was filled in stays
document.querySelector(".every").addEventListener("click", e => {
  const cover = e.target.closest("[data-look]");
  if (!cover || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  const { look, name, template, intro } = cover.dataset, src = cover.querySelector("img").src;
  form.elements.design.value = look;
  form.elements.look.value = src.match(/([^/]+)\.webp/)?.[1] ?? "";
  if (!typed.value.trim() || typed.value === own) typed.value = name;       // a title of one's own stays
  own = name;
  fill(look, src);
  document.getElementById("chosen").textContent = `${name}, ${template}`;
  document.getElementById("intro").textContent = intro;
  const address = new URL(location.href);
  address.searchParams.set("design", look);
  address.searchParams.set("look", src.match(/([^/]+)\.webp/)?.[1] ?? "");
  address.hash = "";
  history.replaceState(null, "", address);           // the same cover after a reload
  document.getElementById("details").scrollIntoView({ behavior: calm(), block: "start" });
});
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
document.querySelector("a[href='#every']").addEventListener("click", e => { e.preventDefault(); document.querySelector(".every").scrollIntoView({ behavior: calm() }); });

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

// --- the cover: one of the photos, or none, and then we choose it. It does not matter who writes the words.
const cover = document.getElementById("cover"), fronts = cover.querySelector(".fronts"), chosenCover = document.getElementById("cover-said");
const large = document.getElementById("preview");
let looking = 0;
async function preview() {                        // the chosen photo as the front page, with the title
  const turn = ++looking, row = picker.cover;
  large.hidden = !row;
  if (!row) return;
  row.large ??= createImageBitmap(row.file, { resizeHeight: 1018, resizeQuality: "medium", imageOrientation: "from-image" });
  const image = await row.large.catch(() => null);
  if (image && turn === looking) await draw(large, image, typed.value.trim() || "Title", form.elements.design.value, form.elements.look.value);
}
function frontOf(row) {
  const button = Object.assign(document.createElement("button"), { type: "button", title: row.file.name });
  const small = Object.assign(document.createElement("canvas"), { width: 60, height: 76 });
  button.setAttribute("aria-label", row.file.name);
  button.append(small);
  row.drawn.then(() => {
    if (!row.canvas.width) return;
    small.width = row.canvas.width; small.height = row.canvas.height;
    small.getContext("2d").drawImage(row.canvas, 0, 0);
  });
  button.addEventListener("click", () => { picker.cover = row === picker.cover ? null : row; showFronts(); preview(); });
  return button;
}
function showFronts() {
  const rows = picker.rows.filter(r => r.box.checked);
  if (picker.cover && !picker.cover.box.checked) { picker.cover = null; preview(); }
  const wanted = rows.map(row => row.front ??= frontOf(row));
  if (wanted.length !== fronts.children.length || wanted.some((button, i) => button !== fronts.children[i])) fronts.replaceChildren(...wanted);
  rows.forEach(row => row.front.setAttribute("aria-pressed", row === picker.cover));
  chosenCover.textContent = picker.cover ? "This one goes on the cover. Tap it again to leave the choice to us." : "Tap one, or leave it to us.";
}

// --- what the AI should know: one question at a time, each can be skipped and changed later
const brief = document.getElementById("brief"), asks = [...brief.querySelectorAll("[data-ask]")];
const ways = [...form.querySelectorAll("[name=story]")].filter(way => !way.disabled);
let way = ways.find(way => way.checked);          // at most one, and none is fine too: then the places for words stay open
const least = JSON.parse(document.getElementById("least").textContent), first = document.getElementById("first");
const editions = [...form.elements.product], fewest = (edition = form.elements.product.value || editions[0].value) => least[form.elements.design.value][edition];
const stages = [...form.querySelectorAll("[data-stage]")];
let wished = null, turned = false;                // the edition asked for, at most one: without any the photos decide; Premium follows from their number alone
editions.forEach(edition => edition.addEventListener("click", () => { wished = edition === wished ? null : edition; ready(); }));      // a second click takes it back
function turn(n) {                                // only an edition that these photos can make can be chosen, so it never has to be refused
  const [small, large] = editions, over = n > +small.dataset.most, under = n < fewest(large.value), said = document.getElementById("turned");
  const few = n < fewest(small.value);            // the edition comes after the photos
  small.disabled = over || few;
  large.disabled = under;
  large.checked = over || wished === large && !under;
  small.checked = !over && !few && wished === small;
  turned = over && wished !== large;
  const when = (edition, text) => { const line = form.querySelector(`[data-when="${edition.value}"]`); line.textContent = text; line.hidden = !text; };
  when(small, over ? `For up to ${small.dataset.most} photos` : few ? `Available from ${fewest(small.value)} photos` : "");
  when(large, under ? `Available from ${fewest(large.value)} photos` : "");
  said.hidden = !over;
  if (over) said.textContent = `You have chosen ${n} photos, so your magazine will be ${large.dataset.name}.`;
}
function tickOff() {                              // the parts of the form at the foot of the window: each opens the next one
  const enough = picker.chosen.length >= fewest(), chosen = enough && editions.some(edition => edition.checked);
  const told = asks.every(ask => ask.dataset.told !== undefined);
  const done = [enough, chosen, chosen && !!way && (way.value !== "1" || told)];
  stages.forEach((stage, i) => {
    stage.classList.toggle("done", done[i]);
    stage.querySelector("[data-done]").hidden = !done[i];
    if (i && !done[i - 1]) stage.setAttribute("aria-disabled", "true"); else stage.removeAttribute("aria-disabled");
  });
}
stages.forEach(stage => stage.addEventListener("click", e => {
  e.preventDefault();
  if (!stage.hasAttribute("aria-disabled")) document.getElementById(stage.dataset.stage).scrollIntoView({ behavior: calm(), block: "start" });
}));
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
function ready() {                                // without photos there is nothing to write about, with too few nothing to make
  const n = picker.chosen.length, some = n > 0;
  turn(n);
  const missing = fewest() - n;
  editions.forEach(e => form.querySelectorAll(`[data-least="${e.value}"]`).forEach(place => { place.textContent = fewest(e.value); }));
  const open = missing <= 0 && editions.some(edition => edition.checked);      // the words come after the edition; what was chosen is remembered
  ways.forEach(one => { one.disabled = !open; one.checked = open && one === way; });
  go.disabled = missing > 0 || busy;
  brief.hidden = !open || way?.value !== "1";
  first.hidden = missing <= 0;
  cover.hidden = missing > 0;
  showFronts();
  if (missing > 0) first.textContent = some ? `A magazine needs at least ${fewest()} photos. Add ${missing} more.` : `Add at least ${fewest()} photos.`;
  note(some && missing > 0 ? first.textContent : "");
  tickOff();
}
ways.forEach(one => one.addEventListener("click", () => {       // a second click takes it back
  way = one === way ? undefined : one;
  ready();
}));
const answer = ask => [[...ask.querySelectorAll("input:checked")].map(i => i.value).join(", "), ask.querySelector("input[type=text]")?.value.trim()].filter(Boolean).join(": ");
function show(at) {
  asks.forEach((ask, i) => {
    const line = ask.querySelector(".asked"), told = ask.dataset.told;
    ask.hidden = i !== at && told === undefined;
    line.hidden = i === at || told === undefined;
    tell(ask);
    ask.querySelector(".asking").hidden = i !== at;
  });
}
function tell(ask) { ask.querySelector(".asked span").textContent = ask.dataset.told || "Skipped"; }      // the answer on its line
function leave(ask) {
  ask.dataset.told = answer(ask);
  const next = asks.findIndex(a => a.dataset.told === undefined);
  show(next);
  tickOff();
  asks[next]?.querySelector("input, button:not(.asked)")?.focus({ preventScroll: true });
}
picker.changed = ready;
brief.addEventListener("click", e => {
  const ask = e.target.closest("[data-ask]");
  if (!ask) return;
  if (e.target.closest(".asked")) show(asks.indexOf(ask));
  if ("next" in e.target.dataset) leave(ask);
  if ("skip" in e.target.dataset) {
    ask.querySelectorAll("input").forEach(i => { if (i.type === "checkbox") i.checked = false; else i.value = ""; });
    leave(ask);
  }
});
chips(brief);
brief.addEventListener("keydown", e => {
  if (e.key === "Enter" && e.target.type === "text") { e.preventDefault(); leave(e.target.closest("[data-ask]")); }
});
show(0);
ready();
if (asked.has("from")) from(asked.get("from"));
