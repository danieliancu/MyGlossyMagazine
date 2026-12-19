import "./look.js";

const deleting = document.getElementById("deleting");

document.addEventListener("click", event => {
  const bin = event.target.closest("[data-delete]");
  if (!bin) return;
  deleting.querySelector("form").action = bin.dataset.delete;
  document.getElementById("deleting-title").textContent = `Delete “${bin.dataset.title}”?`;
  const folder = "folder" in bin.dataset;
  document.getElementById("for-good").hidden = folder;
  document.getElementById("off-list").hidden = !folder;
  deleting.querySelector(".danger").textContent = folder ? "Take off the list" : "Delete";
  deleting.showModal();
});
document.getElementById("keep")?.addEventListener("click", () => deleting.close());
// Only the list changes: the page stays where it is. Without an answer the form is sent the ordinary way.
deleting.querySelector("form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.target, go = form.querySelector(".danger");
  go.disabled = true;
  try {
    const reply = await fetch(form.action, { method: "POST", body: new FormData(form) });
    if (!reply.ok) throw new Error(reply.status);
    const page = new DOMParser().parseFromString(await reply.text(), "text/html"), list = page.getElementById("magazines");
    const fresh = document.adoptNode(list);
    document.getElementById("magazines").replaceWith(fresh);
    for (const place of [".bar > .mine", ".menu > .mine"]) document.querySelector(place).replaceWith(document.adoptNode(page.querySelector(place)));
    const pill = document.querySelector(".mine .count");       // the number in the footer goes with the list too
    document.querySelectorAll(".mine .count").forEach(old => old.replaceWith(pill.cloneNode(true)));
    window.htmx?.process(fresh);
    deleting.close();
    document.getElementById("toasts").replaceChildren(...page.querySelectorAll(".toast"));
  } catch { form.submit(); } finally { go.disabled = false; }
});

// --- by occasion, theme or style: the shelves show the covers that belong to it
// The shelves stand side by side like a carousel: they move towards the group that was clicked, one shelf for every
// group passed, and stop on its covers. Until a group is clicked they also move on by themselves, always forwards.
const racks = JSON.parse(document.getElementById("racks").textContent);
const rack = document.querySelector(".rack"), groups = [...document.querySelectorAll("[data-group]")];
let moving = Promise.resolve(), picked = false, rested = 0;
document.querySelector(".groups").addEventListener("click", e => {
  const chosen = e.target.closest("[data-group]");
  if (!chosen) return;
  picked = true;
  moving = moving.then(() => slide(chosen));
});
const REST = 12;                                             // half seconds each group stays
setInterval(() => {
  const box = rack.getBoundingClientRect(), middle = box.top + box.height / 2, used = [rack, document.querySelector(".groups")];
  const wait = picked || phone.matches || still.matches || document.hidden || middle < 0 || middle > innerHeight || document.querySelector("dialog[open]")
    || used.some(part => part.matches(":hover") || part.querySelector(":focus-visible"));      // someone is looking or choosing
  rested = wait ? 0 : rested + 1;
  if (rested < REST) return;
  rested = 0;
  moving = moving.then(() => {
    const now = groups.findIndex(b => b.getAttribute("aria-pressed") === "true");
    return picked ? null : slide(groups[(now + 1) % groups.length], true);
  });
}, 500);
async function slide(chosen, onwards = false) {
  const from = groups.findIndex(b => b.getAttribute("aria-pressed") === "true"), to = groups.indexOf(chosen);
  if (from === to) return;
  groups.forEach(b => b.setAttribute("aria-pressed", b === chosen));
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) { fillRack(rack, chosen.dataset.group); return; }
  const way = onwards ? 1 : Math.sign(to - from), steps = onwards ? 1 : Math.abs(to - from), gap = 24;
  // The rack stays where it is, a window onto the shelves: a strip holding this shelf, the ones passed on the way and the
  // chosen one slides through it, and whatever is outside the window is cut off.
  const strip = document.createElement("div");
  strip.className = "strip";
  for (let k = 0; k <= steps; k++) {
    const copy = rack.cloneNode(true);
    copy.removeAttribute("id");
    copy.classList.add("passing");
    copy.style.left = `calc(${-way * k} * (100% + ${gap}px))`;
    if (k) fillRack(copy, groups[(from + way * k) % groups.length].dataset.group);
    strip.append(copy);
  }
  await Promise.all([...strip.querySelectorAll(".place:not([hidden]) img")].map(i => i.decode().catch(() => {})));
  rack.append(strip);
  rack.classList.add("sliding");
  await strip.animate([{ transform: "none" }, { transform: `translateX(calc(${way * steps} * (100% + ${gap}px)))` }],
    { duration: 420 + 260 * steps, easing: "cubic-bezier(.45,0,.2,1)" }).finished;
  fillRack(rack, chosen.dataset.group);
  rack.classList.remove("sliding");
  strip.remove();
}
function fillRack(shelves, group) {
  const covers = racks[group];
  shelves.querySelectorAll(":scope > .board .cover").forEach((cover, i) => {
    const shown = covers[i], image = cover.querySelector("img");
    cover.closest(".place").hidden = !shown;                 // fewer covers than places: the shelf keeps them apart
    if (!shown) return;
    const [design, slug, name] = shown;
    cover.removeAttribute("tabindex");
    Object.assign(cover.dataset, { look: design, name });
    cover.setAttribute("aria-label", `Look inside ${name}`);
    image.src = image.src.replace(/[^/]+\/[^/]+$/, `${design}/${slug}.webp`);
  });
}

// --- the wide photo rises more slowly than the page; it is half as high again as its place, so no edge shows
const wide = document.querySelector(".landscape"), photos = wide.querySelector(".photos"), still = matchMedia("(prefers-reduced-motion: reduce)");
let waiting = false;
function drift() {
  waiting = false;
  const box = wide.getBoundingClientRect(), way = (innerHeight + box.height) / 2;
  const place = Math.min(Math.max((box.top + box.height / 2 - innerHeight / 2) / way, -1), 1);   // 1 enters below, -1 has left above
  photos.style.transform = still.matches ? "" : `translateY(${-place * box.height / 4}px)`;
}
const ask = () => { if (!waiting) { waiting = true; requestAnimationFrame(drift); } };
addEventListener("scroll", ask, { passive: true });
addEventListener("resize", ask);
drift();

// --- the wide photos and their titles take turns
const turns = [[...photos.querySelectorAll("img")], [...wide.querySelector(".stories").children]];
let shown = 0;
setInterval(() => {
  if (document.hidden || still.matches) return;
  shown = (shown + 1) % turns[0].length;
  turns.forEach(group => group.forEach((one, i) => one.classList.toggle("on", i === shown)));
}, 4000);

// --- on a phone the covers are a carousel: one in the middle, its neighbours at the sides, and no end. The button under it
// makes the one in the middle. It turns by itself until it is touched, and again when another group is chosen.
const every = document.querySelector(".every"), make = document.querySelector(".begin.this"), phone = matchMedia("(max-width: 800px)");
const tracks = [...every.querySelectorAll(".track")], SPARE = 4;
const inView = () => tracks.find(track => track.clientWidth);
const stepOf = track => track.children[SPARE + 1].offsetLeft - track.children[SPARE].offsetLeft;
const placeOf = track => Math.min(Math.max(Math.round(track.scrollLeft / stepOf(track)), 0), track.children.length - 1);
const goTo = (track, place, behavior) => track.scrollTo({ left: place * stepOf(track), behavior });
let touching = false, touched = false, resting, turning;

for (const track of tracks) {
  // The last covers stand once more before the first and the first after the last; only a phone shows these copies.
  const own = [...track.children], copy = (li, nth) => {
    const twin = li.cloneNode(true);
    twin.className = "twin"; twin.dataset.nth = nth; twin.setAttribute("aria-hidden", "true");
    twin.querySelector("a").tabIndex = -1;
    return twin;
  };
  own.forEach((li, nth) => { li.dataset.nth = nth; });
  track.prepend(...own.slice(-SPARE).map((li, i) => copy(li, own.length - SPARE + i)));
  track.append(...own.slice(0, SPARE).map(copy));
  track.dataset.now = 0;
  track.classList.add("round");
  new ResizeObserver(() => stand(track)).observe(track);     // also when a hidden row is shown
}
/** Puts the cover that was in the middle there again, without moving: its own place, not that of a copy. */
function stand(track) {
  if (phone.matches && track.clientWidth) { goTo(track, SPARE + +track.dataset.now, "instant"); follow(); }
}
function follow() {
  const track = inView();
  if (!phone.matches || !track) return;
  const { nth } = track.children[placeOf(track)].dataset;
  track.dataset.now = nth;
  for (const li of track.children) li.classList.toggle("now", li.dataset.nth === nth);       // the copy too, so that changing places is not seen
  const cover = track.querySelector("li.now:not(.twin) a");
  if (make.getAttribute("href") === cover.dataset.make) return;
  make.href = cover.dataset.make;
  make.querySelector("span").textContent = `: ${cover.querySelector("b").textContent}`;
}
function rest() {                                            // once it lies still on a copy, it goes on from the cover itself
  clearTimeout(resting);
  resting = setTimeout(() => {
    const track = inView();
    if (phone.matches && track && !touching && track.children[placeOf(track)].classList.contains("twin")) stand(track);
  }, 140);
}
every.addEventListener("scroll", () => { follow(); rest(); }, { passive: true, capture: true });      // of the rows inside it
every.addEventListener("touchstart", () => { touching = true; }, { passive: true });
for (const kind of ["touchend", "touchcancel"]) every.addEventListener(kind, () => { touching = false; rest(); }, { passive: true });
every.addEventListener("click", e => {                       // an arrow or a neighbour moves it on; the cover in the middle opens
  const arrow = e.target.closest(".slide");
  if (arrow && phone.matches) {
    e.stopPropagation();
    const track = inView();
    goTo(track, placeOf(track) + +arrow.dataset.slide, still.matches ? "instant" : "smooth");
    return;
  }
  const li = e.target.closest(".track li"), track = li?.parentElement;
  if (!li || !phone.matches || li.classList.contains("now")) return;
  e.preventDefault(); e.stopPropagation();
  goTo(track, [...track.children].indexOf(li), still.matches ? "instant" : "smooth");
}, true);
for (const place of [every, make]) for (const kind of ["pointerdown", "keydown", "focusin"]) place.addEventListener(kind, e => {
  touched = !e.target.closest(".tabs");
  if (!touched) goOn();
});
function goOn() { clearInterval(turning); turning = setInterval(turn, 4000); }
function turn() {
  const track = inView();
  if (touched || !phone.matches || !track || document.hidden || still.matches || document.querySelector("dialog[open], .menu.unfolded")) return;
  const box = track.getBoundingClientRect();
  if (box.top < 0 || box.bottom > innerHeight) return;       // only while the whole of it is seen
  goTo(track, placeOf(track) + 1, "smooth");
}
goOn();
tracks.forEach(stand);
