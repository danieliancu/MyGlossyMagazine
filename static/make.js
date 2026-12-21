// "Make it yours", after the photos: the edition, who writes the words and the cover. Nothing here can be refused later:
// an edition the photos cannot make is not offered, and the details we ask for are all optional: they never hold it up.
import { draw } from "./cover.js";
import { wait } from "./wait.js";

const form = document.getElementById("make"), go = document.getElementById("go"), error = document.getElementById("error");
const story = document.getElementById("story"), brief = document.getElementById("brief");

// --- the bar beside the button: Your edition, Words, Your cover. A part is ticked once it is seen and, for the edition,
// chosen; Words and the cover are optional, so seeing them is enough.
const stages = [...form.querySelectorAll("[data-stage]")], seen = new Set();
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
function mark(edition) {
  const done = { edition, texts: seen.has("texts"), cover: seen.has("cover") || !!form.querySelector("[name=cover]:checked")?.value };
  stages.forEach(stage => {
    stage.classList.toggle("done", done[stage.dataset.stage]);
    stage.querySelector("[data-done]").hidden = !done[stage.dataset.stage];
  });
}
stages.forEach(stage => stage.addEventListener("click", e => {
  e.preventDefault();
  document.getElementById(stage.dataset.stage).scrollIntoView({ behavior: calm(), block: "start" });
}));
const watch = new IntersectionObserver(entries => {
  entries.forEach(entry => { if (entry.isIntersecting) seen.add(entry.target.id); });
  mark(!!form.querySelector("[name=product]:checked"));
}, { threshold: 0.35 });
["texts", "cover"].forEach(id => watch.observe(document.getElementById(id)));

function ready() {
  const edition = !!form.querySelector("[name=product]:checked");
  mark(edition);
  if (brief) brief.hidden = !story.checked;
  go.title = edition ? "" : "Choose your edition first";
  error.textContent = "";
  return edition;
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

ready();
