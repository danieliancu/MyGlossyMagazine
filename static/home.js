import { Flip } from "./flip.js";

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

// --- look inside a template
const looks = {};
document.addEventListener("click", e => {
  const opener = e.target.closest("[data-look]");
  if (!opener || e.ctrlKey || e.metaKey || e.shiftKey) return;   // a new tab shows the page of its own
  e.preventDefault();
  looks[opener.dataset.look](opener);
});
document.querySelectorAll(".look").forEach(look => {
  const stage = look.querySelector(".open"), pages = stage.dataset.pages.split(" ");
  const title = look.querySelector("header b"), template = title.textContent;
  const flip = new Flip(stage, pages, (shown, first, last) => {
    const text = `${shown.length > 1 ? `Pages ${shown[0]} and ${shown[1]}` : `Page ${shown[0]}`} of ${pages.length}`;
    look.querySelector(".where").textContent = text;
    stage.setAttribute("aria-label", text);
    look.querySelector("[data-turn='-1']").disabled = first;
    look.querySelector("[data-turn='1']").disabled = last;
  });
  looks[look.id.slice(5)] = opener => {
    title.textContent = [opener.dataset.name, template].filter(Boolean).join(", ");
    flip.finish?.();
    pages[0] = opener.querySelector("img").src;                // the cover that was clicked
    const link = look.querySelector("a.button"), to = new URL(link.href);      // what is made starts with the same cover
    to.searchParams.set("look", opener.querySelector("img").src.match(/([^/]+)\.webp/)?.[1] ?? "");
    link.href = to;
    flip.show(0); look.showModal();
  };
  look.addEventListener("click", e => {
    if (e.target.dataset.turn) flip.turn(+e.target.dataset.turn);
    if (e.target === look || "close" in e.target.dataset) look.close();
  });
  look.addEventListener("keydown", e => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (step) { e.preventDefault(); flip.turn(step); }
  });
});

// --- by occasion, theme or style: the shelves show the covers that belong to it
// The shelves stand side by side like a carousel: they move towards the group that was clicked, one shelf for every
// group passed, and stop on its covers.
const racks = JSON.parse(document.getElementById("racks").textContent);
const rack = document.querySelector(".rack"), groups = [...document.querySelectorAll("[data-group]")];
let moving = Promise.resolve();
document.querySelector(".groups").addEventListener("click", e => {
  const chosen = e.target.closest("[data-group]");
  if (!chosen) return;
  moving = moving.then(() => slide(chosen));
});
async function slide(chosen) {
  const from = groups.findIndex(b => b.getAttribute("aria-pressed") === "true"), to = groups.indexOf(chosen);
  if (from === to) return;
  groups.forEach(b => b.setAttribute("aria-pressed", b === chosen));
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) { fillRack(rack, chosen.dataset.group); return; }
  const way = Math.sign(to - from), steps = Math.abs(to - from), gap = 24;
  // The rack stays where it is, a window onto the shelves: a strip holding this shelf, the ones passed on the way and the
  // chosen one slides through it, and whatever is outside the window is cut off.
  const strip = document.createElement("div");
  strip.className = "strip";
  for (let k = 0; k <= steps; k++) {
    const copy = rack.cloneNode(true);
    copy.removeAttribute("id");
    copy.classList.add("passing");
    copy.style.left = `calc(${-way * k} * (100% + ${gap}px))`;
    if (k) fillRack(copy, groups[from + way * k].dataset.group);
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

// --- on a phone one cover is seen at a time, and the button under it makes that magazine
const every = document.querySelector(".every"), make = document.querySelector(".begin.this");
function follow() {
  const track = every.querySelector(".slider:not([hidden]) .track"), [first, second] = track.children;
  const step = second ? second.offsetLeft - first.offsetLeft : 1;
  const cover = track.children[Math.round(track.scrollLeft / (step || 1))]?.querySelector("a");
  if (!cover || make.getAttribute("href") === cover.dataset.make) return;
  make.href = cover.dataset.make;
  make.querySelector("span").textContent = `: ${cover.querySelector("b").textContent}`;
}
every.addEventListener("scroll", follow, { passive: true, capture: true });      // of the rows inside it
for (const kind of ["click", "keydown"]) every.addEventListener(kind, follow);      // after the tabs have changed the row
follow();
