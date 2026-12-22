// The search in the menu: the results appear while one types. What suits the words is decided on the server (apps/magazines/semantic.py).
import { unfold } from "./site.js";

const form = document.querySelector(".search"), field = form.querySelector("input"), panel = form.querySelector(".found");
const list = document.getElementById("found"), nothing = form.querySelector(".nothing"), said = form.querySelector("[role=status]");
const menu = document.getElementById("menu"), seek = document.querySelector(".seek");

let active = -1, answered = "", asking = null;
const tidy = text => text.trim().replace(/\s+/g, " ");
async function ask(question) {                         // null: another letter was typed, or we cannot be reached
  asking?.abort();
  const mine = asking = new AbortController();
  try {
    await new Promise(go => setTimeout(go, 90));       // not for every letter of a quick typist
    if (mine.signal.aborted) return null;
    const reply = await fetch(`${form.dataset.index}?q=${encodeURIComponent(question)}`, { signal: mine.signal });
    return reply.ok ? (await reply.json()).entries : null;
  } catch { return null; }
}

const options = () => [...list.querySelectorAll("[role=option]")];
function mark(at) {
  active = at;
  options().forEach((option, i) => option.setAttribute("aria-selected", i === at));
  if (at < 0) field.removeAttribute("aria-activedescendant");
  else { field.setAttribute("aria-activedescendant", `found-${at}`); options()[at].scrollIntoView({ block: "nearest" }); }
}
function show(open) {
  panel.hidden = !open;
  field.setAttribute("aria-expanded", open);
  if (!open) mark(-1);
}
// What found nothing is told to us once somebody has stopped typing, only the words: so we learn what to add.
const told = new Set();
let waiting;
function missed(question) {
  if (!question || told.has(question)) return;
  told.add(question);
  const body = new FormData();
  body.set("q", question);
  navigator.sendBeacon(form.dataset.missed, body);
}
async function update() {
  clearTimeout(waiting);
  const asked = tidy(field.value);
  if (!asked) return suggest();
  if (asked === answered) { show(true); return; }
  const found = await ask(asked);
  if (!found || tidy(field.value) !== asked) return;
  answered = asked;
  draw(found);
  nothing.hidden = found.length > 0;
  if (!found.length) waiting = setTimeout(missed, 2000, asked);
  said.textContent = found.length ? `${found.length} result${found.length > 1 ? "s" : ""}` : "Nothing found";
  mark(-1);
  show(true);
}
// Before anything is typed: the visitor's own magazines and the first few of every kind, so the box is never empty.
const FEW = 4, LEFT_OUT = new Set(["Help", "Pages"]);
let suggestions = null;
async function suggest() {
  asking?.abort();
  answered = "";
  suggestions ??= fetch(form.dataset.index).then(reply => reply.ok ? reply.json() : null).then(reply => reply?.entries ?? null).catch(() => null);
  const all = await suggestions;
  if (!all) { suggestions = null; show(false); return; }
  if (tidy(field.value) || document.activeElement !== field) return;
  const count = new Map();
  draw(all.filter(e => !LEFT_OUT.has(e.group) && count.set(e.group, (count.get(e.group) ?? 0) + 1).get(e.group) <= (e.group === "My Magazines" ? 5 : FEW)));
  nothing.hidden = true;
  said.textContent = "Suggestions";
  mark(-1);
  show(true);
}
function draw(found) {
  const groups = Map.groupBy ? Map.groupBy(found, e => e.group) : found.reduce((m, e) => m.set(e.group, [...(m.get(e.group) ?? []), e]), new Map());
  let n = 0;
  list.replaceChildren(...[...groups].map(([name, rows]) => {
    const group = document.createElement("div"), head = document.createElement("b");
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", name);
    head.textContent = name;
    head.setAttribute("aria-hidden", "true");
    group.append(head, ...rows.map(row => {
      const link = Object.assign(document.createElement("a"), { href: row.href, id: `found-${n++}`, tabIndex: -1 });
      link.setAttribute("role", "option");
      link.append(Object.assign(document.createElement("span"), { textContent: row.name }));
      if (row.text) link.append(Object.assign(document.createElement("small"), { textContent: row.text }));
      return link;
    }));
    return group;
  }));
}
function close() { show(false); menu.classList.remove("seeking"); seek.setAttribute("aria-expanded", "false"); }

field.addEventListener("focus", update);
field.addEventListener("click", () => { if (panel.hidden) update(); });
field.addEventListener("input", update);
field.addEventListener("keydown", e => {
  const many = options().length, step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (step && many && !panel.hidden) { e.preventDefault(); mark(active < 0 ? (step > 0 ? 0 : many - 1) : (active + step + many) % many); }
  if (e.key === "Escape" && (field.value || !panel.hidden || menu.classList.contains("seeking"))) {
    e.preventDefault();
    e.stopPropagation();                               // the first Escape empties the field, the next one closes the menu
    if (field.value) { field.value = ""; update(); } else if (!panel.hidden && !menu.classList.contains("seeking")) show(false); else { close(); seek.focus(); }
  }
});
form.addEventListener("submit", async e => {
  e.preventDefault();
  if (!tidy(field.value)) return;
  if (tidy(field.value) !== answered || panel.hidden) await update();
  const chosen = options()[active] ?? options()[0];
  if (chosen) chosen.click(); else if (tidy(field.value) === answered) missed(answered);
});
list.addEventListener("click", e => {                  // also when the result is further down the same page
  if (!e.target.closest("a") || e.ctrlKey || e.metaKey || e.shiftKey) return;
  field.value = "";
  close();
  unfold(false);
});
document.addEventListener("click", e => { if (!e.target.closest(".search, .seek")) close(); });
form.addEventListener("focusout", e => { if (e.relatedTarget && !form.contains(e.relatedTarget) && e.relatedTarget !== seek) close(); });

// The magnifier in the bar: on a phone it opens the menu, on a narrow window the field alone; the cursor is in it at once.
seek.addEventListener("click", () => {
  if (getComputedStyle(document.querySelector(".burger")).display !== "none") unfold(true);
  else if (menu.classList.contains("seeking")) return close();
  else { menu.classList.add("seeking"); seek.setAttribute("aria-expanded", "true"); }
  field.focus();
});
