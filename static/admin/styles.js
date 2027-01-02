// Magazines > Styles: the samples in the real faces, and every face of the application in one list. Another face only tries
// itself on the sample; nothing is sent or kept.
const families = JSON.parse(document.getElementById("ts-families").textContent);
const faces = new Map(families.flatMap(f => f.faces.map(face => [face.id, { ...face, family: f }])));
const list = document.getElementById("ts-list"), box = list.querySelector("[role=listbox]"), find = list.querySelector("input");

const loaded = new Map();
function load(id) {                                    // a face is fetched when it is first seen
  const face = faces.get(id);
  if (face && !loaded.has(id)) loaded.set(id, new FontFace(`ts-${id}`, `url("${face.url}")`).load().then(f => document.fonts.add(f)).catch(() => {}));
  return `"ts-${id}", serif`;
}
const seen = new IntersectionObserver(entries => entries.forEach(e => {
  if (!e.isIntersecting) return;
  seen.unobserve(e.target);
  e.target.style.fontFamily = load(e.target.dataset.face);
}), { rootMargin: "200px" });
function wear(element, id) { element.dataset.face = id; seen.unobserve(element); seen.observe(element); }

const light = hex => { const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16)); return 0.299 * r + 0.587 * g + 0.114 * b > 165; };
const upright = faces => faces.find(f => f.weight === "Regular") ?? faces[0];

function tried(row) {                                  // Reset is there while anything is other than in the files
  const caps = row.querySelector(".ts-caps"), other = !!caps && caps.value !== caps.dataset.own, reset = row.querySelector(".ts-reset");
  caps?.classList.toggle("trying", other);
  if (reset) reset.hidden = row.dataset.shown === row.dataset.font && !other;
}
function capitals(row, value) {
  row.querySelector(".ts-caps").value = value;
  row.querySelector(".ts-sample").toggleAttribute("data-upper", !!value);
  tried(row);
}

function show(row, id) {                               // this row in that face: its own, or one tried
  const face = faces.get(id), own = id === row.dataset.font, pick = row.querySelector(".ts-pick"), cell = row.querySelector(".ts-weights");
  row.dataset.shown = id;
  pick.querySelector("span").textContent = face?.family.name ?? id;
  pick.classList.toggle("trying", !own);
  tried(row);
  wear(row.querySelector(".ts-sample"), id);
  cell.replaceChildren(...(face?.family.faces ?? []).map(f => {
    const now = f.id === id, one = Object.assign(document.createElement(now ? "b" : "button"), { textContent: f.weight });
    if (!now) { one.type = "button"; one.title = "Try it on the sample"; one.addEventListener("click", () => show(row, f.id)); }
    return one;
  }));
}
for (const row of document.querySelectorAll(".ts-row")) {
  const sample = row.querySelector(".ts-sample"), { pt, colour, lead, track } = sample.dataset;
  const px = pt * 4 / 3, size = px > 24 ? 24 + (px - 24) * 0.42 : Math.max(px, 13);      // as on paper; the larger the more reduced, so that they stay in the table
  Object.assign(sample.style, { fontSize: `${size}px`, lineHeight: Math.max(lead, 1.05), letterSpacing: `${track}em` });
  if (colour) { sample.style.color = colour; sample.classList.toggle("dark-ground", light(colour)); }
  if (sample.textContent === "") sample.textContent = "Aa";
  const caps = row.querySelector(".ts-caps");
  if (caps) {
    caps.dataset.own = sample.hasAttribute("data-upper") ? "1" : "";
    caps.addEventListener("change", () => capitals(row, caps.value));
  }
  if (!row.querySelector(".ts-pick")) { wear(sample, row.dataset.font); continue; }      // each magazine has its own: nothing to try
  show(row, row.dataset.font);
  row.querySelector(".ts-reset").addEventListener("click", () => { if (caps) capitals(row, caps.dataset.own); show(row, row.dataset.font); row.querySelector(".ts-pick").focus(); });
}

for (const fold of document.querySelectorAll(".ts-folds")) {      // shut, a table shows its head and its first lines (styles.css)
  const turn = shut => {
    fold.classList.toggle("shut", shut);
    fold.scrollTop = 0;
    fold.querySelector(".ts-fold").setAttribute("aria-expanded", !shut);
    [...fold.querySelectorAll("tbody tr")].slice(2).forEach(line => { line.inert = shut; });      // what is out of sight is not stepped into
  };
  turn(true);
  fold.querySelector("thead").addEventListener("click", () => turn(!fold.classList.contains("shut")));
}

// --- the list of every face
let row = null, at = -1;
const options = () => [...box.querySelectorAll("[role=option]")];
function fill() {
  const asked = find.value.trim().toLowerCase(), now = faces.get(row.dataset.shown)?.family, used = faces.get(row.dataset.font)?.family;
  const out = [];
  let kind = "";
  for (const f of families.filter(f => f.name.toLowerCase().includes(asked))) {
    if (f.kind !== kind) out.push(Object.assign(document.createElement("h4"), { textContent: kind = f.kind }));
    const option = document.createElement("div"), name = Object.assign(document.createElement("span"), { textContent: f.name });
    option.setAttribute("role", "option");
    option.setAttribute("aria-selected", f === now);
    option.id = `ts-${f.id}`;
    option.append(name, Object.assign(document.createElement("small"), { textContent: f === used ? "✓ in use" : f.print ? "" : "site only" }));
    wear(name, upright(f.faces).id);
    option.addEventListener("click", () => choose(f));
    out.push(option);
  }
  box.replaceChildren(...out.length ? out : [Object.assign(document.createElement("p"), { textContent: "No such font.", style: "padding:8px" })]);
  mark(-1);
}
function mark(to) {
  at = to;
  options().forEach((o, i) => o.classList.toggle("at", i === at));
  const now = options()[at];
  if (now) { now.scrollIntoView({ block: "nearest" }); find.setAttribute("aria-activedescendant", now.id); } else find.removeAttribute("aria-activedescendant");
}
function choose(family) {
  const own = faces.get(row.dataset.font);             // the same weight where this family has it
  show(row, family === own?.family ? row.dataset.font : (family.faces.find(f => f.weight === own?.weight) ?? upright(family.faces)).id);
  close(true);
}
function close(back) {
  if (!row) return;
  const pick = row.querySelector(".ts-pick");
  pick.setAttribute("aria-expanded", "false");
  list.hidden = true;
  row = null;
  if (back) pick.focus();
}
document.addEventListener("click", e => {
  const pick = e.target.closest(".ts-pick");
  if (!pick) { if (!list.contains(e.target)) close(); return; }
  const mine = pick.closest(".ts-row"), again = row === mine;
  close();
  if (again) return;
  row = mine;
  pick.setAttribute("aria-expanded", "true");
  find.value = "";
  list.hidden = false;
  fill();
  const place = pick.getBoundingClientRect(), home = list.offsetParent.getBoundingClientRect(), scroll = list.offsetParent.scrollTop;
  const above = place.bottom + list.offsetHeight + 8 > innerHeight && place.top > list.offsetHeight + 8;
  list.style.left = `${Math.max(0, Math.min(place.left, innerWidth - list.offsetWidth - 12) - home.left)}px`;
  list.style.top = `${(above ? place.top - list.offsetHeight - 4 : place.bottom + 4) - home.top + scroll}px`;
  box.querySelector("[aria-selected=true]")?.scrollIntoView({ block: "nearest" });
  find.focus({ preventScroll: true });
});
find.addEventListener("input", fill);
list.addEventListener("keydown", e => {
  const many = options().length, step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (step && many) { e.preventDefault(); mark((at + step + many) % many); }
  if (e.key === "Enter") { e.preventDefault(); (options()[at] ?? options()[0])?.click(); }
  if (e.key === "Escape") { e.stopPropagation(); close(true); }
  if (e.key === "Tab") close(true);
});
