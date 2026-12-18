// --- messages at the bottom: they go by themselves or with a click; those that ask for something stay until they are closed
const toasts = document.getElementById("toasts");
toasts.addEventListener("click", e => { if (e.target.closest(".shut, .toast:not(.stay)") && !e.target.closest("a")) e.target.closest(".toast").remove(); });
toasts.querySelectorAll("[data-once]").forEach(note => {       // the same note is not told again on every visit to the magazine
  const key = `told ${note.dataset.once} ${note.textContent}`;
  if (sessionStorage.getItem(key)) note.remove(); else sessionStorage.setItem(key, "1");
});

// --- the menu: a click elsewhere or Escape closes it
const menus = [...document.querySelectorAll(".menu details")];
document.addEventListener("click", e => menus.forEach(m => { if (!m.contains(e.target)) m.open = false; }));
document.addEventListener("keydown", e => {
  const open = e.key === "Escape" && menus.find(m => m.open);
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
// My Magazines and Edit: the mouse opens the list by itself (site.css), a finger or the keyboard with the button.
const unroll = which => document.querySelectorAll(".unrolls").forEach(door => {
  door.classList.toggle("unrolled", door === which);
  door.querySelector(".unroll")?.setAttribute("aria-expanded", door === which);
});
document.addEventListener("click", e => { const door = e.target.closest(".unroll")?.parentElement; unroll(door?.classList.contains("unrolled") ? null : door); });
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
