// The search in the menu: the results appear while one types. The list is fetched once, when the field is first used.
import { unfold } from "./site.js";

const form = document.querySelector(".search"), field = form.querySelector("input"), panel = form.querySelector(".found");
const list = document.getElementById("found"), nothing = form.querySelector(".nothing"), said = form.querySelector("[role=status]");
const menu = document.getElementById("menu"), seek = document.querySelector(".seek");
const MOST = 8, SMALL = new Set("a an and for from in my of or the to your magazine magazines".split(" "));

// "Mother’s Day" is found as "mothers", "Crème" as "creme"
const plain = text => text.normalize("NFD").replace(/\p{M}|['’]/gu, "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
const split = text => plain(text).split(" ").filter(Boolean);

let entries = null, loading = null, active = -1;
function load() {
  return loading ??= fetch(form.dataset.index).then(reply => { if (!reply.ok) throw new Error(reply.status); return reply.json(); })
    .then(data => { entries = data.entries.map(e => ({ ...e, names: split(e.name), also: split(e.words), rest: split(`${e.group} ${e.text}`) })); })
    .catch(() => { loading = null; });                 // tried again with the next letter
}

// One letter wrong, missing, too many, or two swapped
function near(typed, word) {
  if (typed.length < 4) return false;
  for (const part of [word.slice(0, typed.length - 1), word.slice(0, typed.length), word.slice(0, typed.length + 1)]) {
    let i = 0, a = typed.length, b = part.length;
    while (i < a && i < b && typed[i] === part[i]) i++;
    while (a > i && b > i && typed[a - 1] === part[b - 1]) { a--; b--; }
    if (Math.max(a - i, b - i) <= 1) return true;
    if (a - i === 2 && b - i === 2 && typed[i] === part[i + 1] && typed[i + 1] === part[i]) return true;
  }
  return false;
}
function score(entry, words, fits) {
  let total = 0;
  for (const word of words) {
    const best = entry.names.some(n => n === word) ? 120 : entry.names.some(n => fits(word, n)) ? 100 : entry.also.some(n => fits(word, n)) ? 50
      : word.length > 2 && entry.rest.some(n => fits(word, n)) ? 10 : 0;
    if (!best) return 0;                               // every word has to be found
    total += best;
  }
  return total;
}
function search(text) {
  const all = split(text), telling = all.filter(w => !SMALL.has(w)), words = telling.length ? telling : all;
  for (const fits of [(typed, word) => word.startsWith(typed), near]) {
    const found = entries.map(entry => [score(entry, words, fits), entry]).filter(([points]) => points);
    if (found.length) return found.sort((a, b) => b[0] - a[0]).slice(0, MOST).map(([, entry]) => entry);
  }
  return [];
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
async function update() {
  const asked = field.value;
  if (!plain(asked)) { list.replaceChildren(); said.textContent = ""; show(false); return; }
  if (!entries) { await load(); if (!entries || field.value !== asked) return; }
  const found = search(asked), groups = Map.groupBy ? Map.groupBy(found, e => e.group) : found.reduce((m, e) => m.set(e.group, [...(m.get(e.group) ?? []), e]), new Map());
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
  nothing.hidden = found.length > 0;
  said.textContent = found.length ? `${found.length} result${found.length > 1 ? "s" : ""}` : "Nothing found";
  mark(-1);
  show(true);
}
function close() { show(false); menu.classList.remove("seeking"); seek.setAttribute("aria-expanded", "false"); }

field.addEventListener("focus", () => { load(); if (field.value) update(); });
field.addEventListener("input", update);
field.addEventListener("keydown", e => {
  const many = options().length, step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (step && many && !panel.hidden) { e.preventDefault(); mark(active < 0 ? (step > 0 ? 0 : many - 1) : (active + step + many) % many); }
  if (e.key === "Escape" && (field.value || menu.classList.contains("seeking"))) {
    e.preventDefault();
    e.stopPropagation();                               // the first Escape empties the field, the next one closes the menu
    if (field.value) { field.value = ""; update(); } else { close(); seek.focus(); }
  }
});
form.addEventListener("submit", async e => {
  e.preventDefault();
  if (!plain(field.value)) return;
  if (!entries || panel.hidden) await update();
  (options()[active] ?? options()[0])?.click();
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
