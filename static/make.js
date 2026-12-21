// "Make it yours", after the photos: the edition, who writes the words and the cover. Nothing here can be refused later:
// an edition the photos cannot make is not offered, and the questions only open when we are asked to write.
import { chips } from "./chips.js";
import { draw } from "./cover.js";
import { wait } from "./wait.js";

const form = document.getElementById("make"), go = document.getElementById("go"), error = document.getElementById("error");
const story = document.getElementById("story"), brief = document.getElementById("brief");
const asks = brief ? [...brief.querySelectorAll("[data-ask]")] : [];

function ready() {
  const edition = !!form.querySelector("[name=product]:checked");
  const told = !story?.checked || asks.every(ask => ask.dataset.told !== undefined);
  if (brief) brief.hidden = !story.checked;
  go.title = !edition ? "Choose your edition first" : !told ? "Answer or skip the questions first" : "";
  error.textContent = "";
  return edition && told;
}
form.addEventListener("change", ready);
form.addEventListener("submit", event => {
  if (!ready()) { event.preventDefault(); error.textContent = go.title; }
});

// --- the cover: the photo tapped, or none and we choose
const said = document.getElementById("cover-said");
const preview = document.getElementById("front-preview"), wide = matchMedia("(min-width: 801px)");      // on a phone the tiles say enough
async function cover(one) {
  if (!one?.value || !wide.matches) { preview.hidden = true; return; }
  // a look with a cover of its own: drawn by us, as the magazine will make it, in the colours this photo asks for
  const own = form.dataset.own, photo = new Image();
  photo.src = own ? own.replace("00000000-0000-0000-0000-000000000000", one.value) : one.dataset.large;
  const shown = await wait(photo.decode().then(() => true, () => false));
  if (form.querySelector("[name=cover]:checked") !== one) return;          // another was tapped in the meantime
  const canvas = preview.querySelector("canvas");
  if (own && shown) {
    canvas.width = photo.naturalWidth; canvas.height = photo.naturalHeight;
    canvas.getContext("2d").drawImage(photo, 0, 0);
  } else {
    if (own) { photo.src = one.dataset.large; await wait(photo.decode().catch(() => {})); }        // not drawn just now: the title on the photo
    await draw(canvas, photo, form.dataset.title, form.dataset.design, form.dataset.look);
  }
  preview.hidden = false;
}
form.querySelectorAll("[name=cover]").forEach(one => one.addEventListener("change", () => {
  said.textContent = one.value ? "This one goes on the cover." : "Tap a photo for the cover, or leave it to us.";
  cover(one);
}));
wide.addEventListener("change", () => cover(form.querySelector("[name=cover]:checked")));

// --- the questions: one at a time, each can be skipped and changed later
const answer = ask => [[...ask.querySelectorAll("input:checked")].map(i => i.value).join(", "), ask.querySelector("input[type=text]")?.value.trim()].filter(Boolean).join(": ");
function show(at) {
  asks.forEach((ask, i) => {
    const line = ask.querySelector(".asked"), told = ask.dataset.told;
    ask.hidden = i !== at && told === undefined;
    line.hidden = i === at || told === undefined;
    ask.querySelector(".asked span").textContent = told || "Skipped";
    ask.querySelector(".asking").hidden = i !== at;
  });
}
function leave(ask) {
  ask.dataset.told = answer(ask);
  const next = asks.findIndex(a => a.dataset.told === undefined);
  show(next);
  ready();
  asks[next]?.querySelector("input, button:not(.asked)")?.focus({ preventScroll: true });
}
if (brief) {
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
  brief.addEventListener("keydown", e => {
    if (e.key === "Enter" && e.target.type === "text") { e.preventDefault(); leave(e.target.closest("[data-ask]")); }
  });
  chips(brief);
  show(0);
}
ready();
