import { begin, end, over } from "./wait.js";

// --- messages at the bottom: they go by themselves or with a click; those that ask for something stay until they are closed
const toasts = document.getElementById("toasts");
toasts.addEventListener("click", e => { if (e.target.closest(".shut, .toast:not(.stay)") && !e.target.closest("a")) e.target.closest(".toast").remove(); });
// a message that stays until it is closed, and once closed is not told again in this visit to the site
toasts.querySelectorAll("[data-shut-once]").forEach(note => {
  const key = `shut ${note.dataset.shutOnce} ${note.querySelector("p").textContent}`;
  if (sessionStorage.getItem(key)) return note.remove();
  note.querySelector(".shut").addEventListener("click", () => sessionStorage.setItem(key, "1"));
});
toasts.querySelectorAll("[data-once]").forEach(note => {       // the same note is not told again on every visit to the magazine
  const key = `told ${note.dataset.once} ${note.textContent}`;
  if (sessionStorage.getItem(key)) note.remove(); else sessionStorage.setItem(key, "1");
});

// --- the menu: a click elsewhere or Escape closes it
const menus = [...document.querySelectorAll(".menu details")];
const lists = [...menus, ...document.querySelectorAll(".tongues")];      // and the languages of Inside the magazine
document.addEventListener("click", e => lists.forEach(m => { if (!m.contains(e.target)) m.open = false; }));
document.addEventListener("keydown", e => {
  const open = e.key === "Escape" && lists.find(m => m.open);
  if (open) { open.open = false; open.querySelector("summary").focus(); }
});
// With a mouse it opens as soon as the pointer is there; touch and keyboard use the click.
menus.forEach(menu => {
  let leaving;
  menu.addEventListener("pointerenter", e => {
    if (e.pointerType !== "mouse") return;
    clearTimeout(leaving);
    menus.forEach(m => { m.open = m === menu; });
  });
  menu.addEventListener("pointerleave", e => { if (e.pointerType === "mouse") leaving = setTimeout(() => { menu.open = false; }, 150); });
  menu.querySelector("summary").addEventListener("click", e => { if (e.pointerType === "mouse") { e.preventDefault(); menu.open = true; } });
});
// At the right of an open panel: the cover of the magazine pointed at, or the magazines for that person. Not on a phone.
const roomy = matchMedia("(min-width: 701px)"), magazines = new Map([...document.querySelectorAll(".menu [data-cover]")].map(a => [a.getAttribute("href"), a]));
const front = (link, name) => {
  const a = Object.assign(document.createElement("a"), { href: link.href }), img = Object.assign(document.createElement("img"), { src: link.dataset.cover, alt: "", width: 720, height: 1018 });
  a.append(img);
  if (name) a.append(link.textContent); else Object.assign(a, { className: "front", tabIndex: -1, ariaHidden: "true" });      // the link itself says it already
  return a;
};
menus.forEach(menu => {
  const links = [...menu.querySelectorAll("[data-cover], [data-holds]")], beside = menu.querySelector(".beside");
  let resting, shown;
  const show = link => {
    if (link === shown || !roomy.matches) return;
    shown = link;
    links.forEach(a => a.classList.toggle("on", a === link));
    const several = link.dataset.holds?.split(" ").map(to => magazines.get(to)).filter(Boolean);
    beside.classList.toggle("several", !!several);
    beside.replaceChildren(...(several ? several.map(a => front(a, true)) : [front(link)]));
  };
  menu.addEventListener("toggle", () => {
    if (!menu.open || !roomy.matches) return;
    show(shown ?? links[0]);
    links.forEach(a => { if (a.dataset.cover) new Image().src = a.dataset.cover; });      // ready before they are pointed at
  });
  links.forEach(link => {
    // only where the pointer rests: on its way to the pictures it crosses other links
    link.addEventListener("pointerenter", () => { clearTimeout(resting); resting = setTimeout(show, 90, link); });
    link.addEventListener("pointerleave", () => clearTimeout(resting));
    link.addEventListener("focus", () => show(link));
  });
});
// My Magazines and Edit: the mouse opens the list by itself (site.css), a finger or the keyboard with the button.
const unroll = which => document.querySelectorAll(".unrolls").forEach(door => {
  door.classList.toggle("unrolled", door === which);
  door.querySelector(".unroll")?.setAttribute("aria-expanded", door === which);
});
document.addEventListener("click", e => {
  if (e.target.closest("[data-keep]")) return;            // opens a submenu: the menu stays open
  const door = e.target.closest(".unroll")?.parentElement; unroll(door?.classList.contains("unrolled") ? null : door);
});
document.addEventListener("keydown", e => {
  const door = e.key === "Escape" && document.querySelector(".unrolls.unrolled");
  if (door) { unroll(null); door.querySelector(".unroll").focus(); }
});
// On a phone the three lists are behind one button.
const burger = document.querySelector(".burger"), menu = document.getElementById("menu");
export const unfold = open => { menu.classList.toggle("unfolded", open); burger.setAttribute("aria-expanded", open); };
burger?.addEventListener("click", () => unfold(burger.getAttribute("aria-expanded") !== "true"));
if (burger) {
  document.addEventListener("click", e => { if (!e.target.closest(".menu, .burger, .seek") || e.target.closest(".menu .mine a, .menu a.mine")) unfold(false); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && menu.classList.contains("unfolded")) { unfold(false); burger.focus(); } });
}

// --- rows that move sideways between two arrows
document.querySelectorAll(".slider").forEach(slider => {
  const track = slider.querySelector(".track"), [back, on] = slider.querySelectorAll("[data-slide]");
  const update = () => {
    back.disabled = track.scrollLeft < 2;
    on.disabled = track.scrollLeft > track.scrollWidth - track.clientWidth - 2;
  };
  for (const arrow of [back, on]) arrow.addEventListener("click", () => {
    const gap = parseFloat(getComputedStyle(track).columnGap) || 0, calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    track.scrollBy({ left: +arrow.dataset.slide * (track.clientWidth + gap), behavior: calm ? "auto" : "smooth" });
  });
  track.addEventListener("scroll", update, { passive: true });
  new ResizeObserver(update).observe(track);     // also when a hidden row is shown
});

// --- tabs
document.querySelectorAll("[role=tablist]").forEach(list => {
  const tabs = [...list.querySelectorAll("[role=tab]")];
  const choose = tab => tabs.forEach(t => {
    t.setAttribute("aria-selected", t === tab);
    t.tabIndex = t === tab ? 0 : -1;
    document.getElementById(t.getAttribute("aria-controls")).hidden = t !== tab;
  });
  list.addEventListener("click", e => { if (tabs.includes(e.target)) choose(e.target); });
  list.addEventListener("keydown", e => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!step) return;
    const next = tabs[(tabs.indexOf(e.target) + step + tabs.length) % tabs.length];
    choose(next);
    next.focus();
  });
});

// --- going to another page: past half a second a spinner stands in front until it is there (wait.js)
// Only what really leaves the page: not a new tab, a download, a place on the same page, or what a script takes over.
const leaves = a => !a.target || a.target === "_self";
document.addEventListener("click", e => {
  const a = e.target.closest("a[href]");
  if (!a || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || !leaves(a) || a.origin !== location.origin) return;
  if (a.hasAttribute("download") || a.hasAttribute("data-download") || a.matches("[hx-get], [hx-post], [hx-boost]")) return;
  if (a.pathname === location.pathname && a.search === location.search && a.hash) return;
  setTimeout(() => { if (!e.defaultPrevented) begin(); });       // after every other listener has had its say
});
document.addEventListener("submit", e => {
  const form = e.target;
  if (!leaves(form) || form.hasAttribute("data-download") || form.method === "dialog") return;
  setTimeout(() => { if (!e.defaultPrevented) begin(); });
});
// The browser asked whether to leave and the person stays: nothing is being waited for any more. (While it asks, no timer runs.)
addEventListener("beforeunload", e => setTimeout(() => { if (e.defaultPrevented) over(); }));
// htmx: only what was asked for with a click or a form, never the lists that refresh themselves
document.addEventListener("htmx:beforeRequest", e => {
  const asked = e.detail.requestConfig?.triggeringEvent?.type;
  if (["click", "submit", "change"].includes(asked)) { e.detail.xhr.waited = true; begin(); }
});
document.addEventListener("htmx:afterRequest", e => { if (e.detail.xhr?.waited) end(); });
