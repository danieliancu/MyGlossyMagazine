// "Make it yours", after the photos: the edition, who writes the words and the cover. Nothing here can be refused later:
// an edition the photos cannot make is not offered, and the details we ask for are all optional: they never hold it up.
// The three parts are chosen, not guessed: the button waits until each of them is.
import { draw } from "./cover.js";
import { wait } from "./wait.js";

const form = document.getElementById("make"), go = document.getElementById("go"), error = document.getElementById("error");
const brief = document.getElementById("brief"), pick = document.getElementById("cover-pick");
const checked = name => form.querySelector(`[name=${name}]:checked`);

// --- the bar beside the button: Your edition, Words, Your cover. Each turns green once it is chosen, and the magazine
// can be made when all three are: a cover photo is chosen, or left to us.
const stages = [...form.querySelectorAll("[data-stage]")];
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
stages.forEach(stage => stage.addEventListener("click", e => {
  e.preventDefault();
  document.getElementById(stage.dataset.stage).scrollIntoView({ behavior: calm(), block: "start" });
}));

function ready() {
  const way = checked("cover_way")?.value;
  const done = { edition: !!checked("product"), texts: !!checked("story"), cover: way === "us" || (way === "photo" && !!checked("cover")) };
  stages.forEach(stage => {
    stage.classList.toggle("done", done[stage.dataset.stage]);
    stage.querySelector("[data-done]").hidden = !done[stage.dataset.stage];
  });
  if (brief) brief.hidden = checked("story")?.value !== "1";
  pick.hidden = said.hidden = way !== "photo";
  const all = done.edition && done.texts && done.cover;
  go.disabled = !all;
  go.title = !done.edition ? "Choose your edition first" : !done.texts ? "Choose who writes the words" :
    !done.cover ? (way === "photo" ? "Tap a photo for the cover" : "Choose your cover") : "";
  error.textContent = "";
  return all;
}
form.addEventListener("change", ready);
form.addEventListener("submit", event => {
  if (!ready()) { event.preventDefault(); error.textContent = go.title; }
});

// --- the cover: the photo tapped, or none and we choose
const said = document.getElementById("cover-said");
const preview = document.getElementById("front-preview"), wide = matchMedia("(min-width: 801px)");      // beside the photos, on a wide screen
const ask = document.getElementById("front-more"), large = document.getElementById("front-large");     // on a phone: under them, on request
form.querySelectorAll("[name=cover_way]").forEach(one => one.addEventListener("change", () => {
  if (one.value === "us") { form.querySelectorAll("[name=cover]").forEach(c => { c.checked = false; }); preview.hidden = ask.hidden = true; }
}));

// The cover as the magazine will make it, drawn on `canvas`: false when another photo was tapped in the meantime.
async function drawn(one, canvas) {
  // a look with a cover of its own: drawn by us, in the colours this photo asks for
  const own = form.dataset.own, photo = new Image();
  photo.src = own ? own.replace("00000000-0000-0000-0000-000000000000", one.value) : one.dataset.large;
  const shown = await wait(photo.decode().then(() => true, () => false));
  if (form.querySelector("[name=cover]:checked") !== one) return false;
  if (own && shown) {
    canvas.width = photo.naturalWidth; canvas.height = photo.naturalHeight;
    canvas.getContext("2d").drawImage(photo, 0, 0);
  } else {
    if (own) { photo.src = one.dataset.large; await wait(photo.decode().catch(() => {})); }        // not drawn just now: the title on the photo
    await draw(canvas, photo, form.dataset.title, form.dataset.design, form.dataset.look);
  }
  return true;
}
async function cover(one) {
  ask.hidden = !one?.value || wide.matches;
  if (!one?.value || !wide.matches) { preview.hidden = true; return; }
  if (await drawn(one, preview.querySelector("canvas"))) preview.hidden = false;
}
form.querySelectorAll("[name=cover]").forEach(one => one.addEventListener("change", () => {
  said.textContent = "This one goes on the cover.";
  cover(one);
}));
wide.addEventListener("change", () => { large.close(); cover(form.querySelector("[name=cover]:checked")); });
ask.querySelector("button").addEventListener("click", async () => {
  const one = form.querySelector("[name=cover]:checked");
  if (one && await drawn(one, large.querySelector("canvas"))) large.showModal();
});
large.querySelector(".shut").addEventListener("click", () => large.close());
large.addEventListener("click", e => { if (e.target === large || e.target.tagName === "CANVAS") large.close(); });   // a tap on it or around it closes it

ready();

// --- too few different photos for any edition: more can be added here, and the screen counts again
const more = document.getElementById("more-photos");
more?.addEventListener("change", async () => {
  const token = form.querySelector("[name=csrfmiddlewaretoken]").value, failed = [];
  let sent = 0;
  more.disabled = true;
  for (const file of more.files) {
    const data = new FormData();
    data.append("photo", file);
    const reply = await fetch(more.dataset.upload, { method: "POST", body: data, headers: { "X-CSRFToken": token } }).catch(() => null);
    if (reply?.ok) sent++;
    else failed.push((await reply?.json().catch(() => null))?.error || `${file.name} could not be sent.`);
  }
  if (sent && !failed.length) return location.reload();
  more.disabled = false;
  const toast = Object.assign(document.createElement("div"), { className: "toast" });
  toast.append(Object.assign(document.createElement("p"), { textContent: failed.join(" ") }),
    Object.assign(document.createElement("button"), { type: "button", className: "shut", title: "Close", ariaLabel: "Close", textContent: "×" }));
  document.getElementById("toasts").append(toast);
  if (sent) setTimeout(() => location.reload(), 4000);
});
