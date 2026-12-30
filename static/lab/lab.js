// The layout lab: boxes drawn over a page of a real magazine, in millimetres, as the templates have them (docs/laborator-layout.md).
"use strict";

const H = 297, PAGE = 210, BLEED = 3, SAFE = 12, GUTTER = 12, SNAP = 1.5;
const $ = id => document.getElementById(id);
const csrf = () => document.querySelector("[name=csrfmiddlewaretoken]").value;
const round = v => Math.round(v * 10) / 10;

// What can be drawn. Each becomes an element of apps/layouts/schema.py (the table in docs/laborator-layout.md).
const TOOLS = [
  ["Poze", [["image", "Poză", {kind: "image"}]]],
  // the roles of a collection's type (editorial_templates/rules.json, looks/<look>/typography.json)
  ["Texte", [
    ["headline", "Titlu serif", {kind: "text", slot: "headline", style: "feature_headline", max_lines: 2}],
    ["standfirst", "Subtitlu", {kind: "text", slot: "standfirst", style: "standfirst"}],
    ["body", "Text serif (lung)", {kind: "text", slot: "body", style: "body", max_lines: 200, subheads: 2}],
    ["glance_title", "Titlu light", {kind: "text", slot: "glance_title", style: "label", max_lines: 1}],
    ["glance", "Text light", {kind: "text", slot: "glance", style: "caption"}],
    ["caption", "Legendă foto", {kind: "text", slot: "caption", style: "caption"}],
    ["quote", "Citat (liber)", {kind: "text", slot: "quote", style: "quote"}],
    ["mark", "Ghilimele mari (liber)", {kind: "text", slot: "mark", style: "quote", max_lines: 1, default_text: "\u201c"}],
  ]],
  ["Elemente", [
    ["tip", "Bulină cu sfat", {kind: "tip", color: "accent"}],
    ["circle", "Cerc", {kind: "circle", color: "accent"}],
    ["contents", "Cuprins", {kind: "contents"}],
    ["number", "Număr mare pe poză", {kind: "contents", numbers: "only", count: 1}],
    ["art", "Accesoriu decupat", {kind: "art"}],
    ["rule", "Linie", {kind: "rule", color: "ink"}],
    ["rect", "Fundal colorat", {kind: "rect", color: "tint"}],
  ]],
];
const PRESETS = Object.fromEntries(TOOLS.flatMap(([, list]) => list.map(([key, label, base]) => [key, {label, base}])));
const KIND_NAMES = {image: "Poză", text: "Text", tip: "Bulină cu sfat", circle: "Cerc", contents: "Cuprins", art: "Accesoriu",
                    rule: "Linie", rect: "Fundal"};
const ALIGN = ["", "left", "center", "right"];

const state = {
  data: null, look: "", design: "", kind: "spread", position: "", example: "", boxes: [], sel: null, tool: null,
  opacity: 0.85, mix: 0.5, guides: true, snap: true, preview: null, findings: [], fits: {}, history: [], future: [],
  name: "", title: "", note: "",
};
let S = 2;                                       // pixels per millimetre on screen

const width = () => state.kind === "spread" ? 2 * PAGE : PAGE;
const design = () => state.data.designs[state.design];
const selected = () => state.boxes.find(b => b.id === state.sel);
const collection = () => state.data.collections.find(c => c.slug === state.look) || {};
const ruled = () => !!collection().rules;          // the collection is drawn on the magazine's rules
const RULES = () => state.data.rules.rules;
const columnsNow = () => state.data.rules.columns[state.kind];
// the role a text plays in the collection's type (apps/layouts/rules.py role_of)
function roleOf(b) {
  if (b.kind !== "text") return "";
  if ((b.slot || "").startsWith("caption_")) return "caption";
  return {body: "text_serif", caption: "text_light", label: "title_light", feature_headline: "title_serif", chapter_title: "title_serif",
          standfirst: "subtitle"}[b.style] || "";
}
const FREE = new Set(["text_light", "title_light", "caption", ""]);
// what goes onto the columns: photographs, rules and the texts that are not placed freely
const onColumns = b => b.kind === "image" || b.kind === "rule" || (b.kind === "text" && !FREE.has(roleOf(b)) && !(b.slot || "").startsWith("tip"));
const label = b => (b.kind === "text" ? (b.slot || b.id) : b.id) + (b.kind === "text" && roleOf(b) ? ` · ${state.data.roles[roleOf(b)]}` : b.style ? ` · ${b.style}` : "");

function toast(message, long) {
  const t = $("toast");
  t.textContent = message;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, long ? 9000 : 4000);
}

async function call(url, options = {}) {
  const response = await fetch(url, {credentials: "same-origin", ...options,
    headers: {"X-CSRFToken": csrf(), ...(options.body && !(options.body instanceof FormData) ? {"Content-Type": "application/json"} : {}), ...(options.headers || {})}});
  const data = response.headers.get("content-type")?.includes("json") ? await response.json() : {};
  if (!response.ok) throw new Error(data.error || `Eroare ${response.status}`);
  return data;
}

// --- history -------------------------------------------------------------------------------------------------------

function remember() {
  state.history.push(JSON.stringify(state.boxes));
  if (state.history.length > 200) state.history.shift();
  state.future = [];
}
function undo() {
  if (!state.history.length) return;
  state.future.push(JSON.stringify(state.boxes));
  state.boxes = JSON.parse(state.history.pop());
  draw();
}
function redo() {
  if (!state.future.length) return;
  state.history.push(JSON.stringify(state.boxes));
  state.boxes = JSON.parse(state.future.pop());
  draw();
}

// --- names ---------------------------------------------------------------------------------------------------------

function unique(base, field = "id", except = null) {
  const used = new Set(state.boxes.filter(b => b !== except).map(b => b[field]).filter(Boolean));
  if (!used.has(base)) return base;
  for (let n = 2; ; n++) if (!used.has(`${base}_${n}`)) return `${base}_${n}`;
}
function nextPhotoSlot() {
  const used = new Set(state.boxes.filter(b => b.kind === "image").map(b => b.slot));
  if (!used.has("hero")) return "hero";
  for (const c of "abcdefghijklmnopqrstuvwxyz") if (!used.has(c)) return c;
  return unique("photo", "slot");
}

function create(key, x, y, w, h) {
  const preset = PRESETS[key];
  const b = {...structuredClone(preset.base), x: round(x), y: round(y), w: round(Math.max(w, 4)), h: round(Math.max(h, 4))};
  if (b.kind === "image") { b.slot = nextPhotoSlot(); b.weight = b.slot === "hero" ? 3 : 1; b.id = b.slot; }
  else if (b.kind === "text") {
    if (b.slot === "caption") {     // drawn by a photograph without a caption of its own, it is that photograph's caption
      const photo = state.boxes.find(o => o.kind === "image" && near(o, b) && !state.boxes.some(t => t.slot === "caption_" + o.slot));
      if (photo) b.slot = "caption_" + photo.slot;
    }
    b.slot = unique(b.slot, "slot");
    b.id = b.slot;
  } else {
    b.id = unique({tip: "badge", circle: "circle", contents: b.numbers === "only" ? "number" : "contents"}[b.kind] || b.kind);
  }
  if (b.kind === "tip" || b.kind === "circle") b.h = b.w = round(Math.max(b.w, b.h));
  if (b.kind === "art") b.src = design().art[0] || "";
  b.id = unique(b.id);
  return b;
}
const near = (a, b) => a.x < b.x + b.w + 4 && b.x < a.x + a.w + 4 && a.y < b.y + b.h + 4 && b.y < a.y + a.h + 4;

// --- drawing -------------------------------------------------------------------------------------------------------

function fit() {
  const stage = $("stage");
  S = Math.max(0.8, Math.min((stage.clientWidth - 48) / width(), (stage.clientHeight - 48) / H));
}

function guides() {
  if (!state.guides) return "";
  const W = width(), grid = design().grid, pages = state.kind === "spread" ? [0, PAGE] : [0];
  let lines = `<rect x="${-BLEED}" y="${-BLEED}" width="${W + 2 * BLEED}" height="${H + 2 * BLEED}" fill="none" stroke="#43a047" stroke-width=".35"/>`;
  lines += `<rect x="0" y="0" width="${W}" height="${H}" fill="none" stroke="#000" stroke-width=".25"/>`;
  if (ruled()) {
    // the type area, its columns and the baseline grid of the running text, as the rules have them
    const R = RULES(), top = R.type_area.top_mm, bottom = H - R.type_area.bottom_mm, step = collection().step_mm;
    for (const [l, r] of columnsNow())
      lines += `<rect x="${l}" y="${top}" width="${r - l}" height="${bottom - top}" fill="#2962ff12" stroke="#2962ff" stroke-width=".2"/>`;
    if (step) for (let y = top + step; y <= bottom + 0.01; y += step)
      lines += `<line x1="0" y1="${y}" x2="${W}" y2="${y}" stroke="#00acc1" stroke-opacity=".28" stroke-width=".15"/>`;
    for (const y of [R.running.head_from_trim_mm, H - R.running.folio_from_trim_mm - 5])
      lines += `<rect x="0" y="${y}" width="${W}" height="5" fill="#ffab0014"/>`;
  } else for (const p of pages) {
    const left = p + SAFE, right = p + PAGE - SAFE;
    lines += `<rect x="${left}" y="${SAFE}" width="${right - left}" height="${H - 2 * SAFE}" fill="none" stroke="#00bcd4" stroke-width=".35" stroke-dasharray="2 1.5"/>`;
    const m = grid.margin_mm, col = (PAGE - 2 * m - (grid.columns - 1) * grid.gap_mm) / grid.columns;
    for (let i = 0; i < grid.columns; i++) {
      const x = p + m + i * (col + grid.gap_mm);
      lines += `<rect x="${x}" y="0" width="${col}" height="${H}" fill="#2962ff0b"/>`;
    }
  }
  if (state.kind === "spread") {
    lines += `<rect x="${PAGE - GUTTER}" y="0" width="${2 * GUTTER}" height="${H}" fill="#ff408114"/>`;
    lines += `<line x1="${PAGE}" y1="0" x2="${PAGE}" y2="${H}" stroke="#ff4081" stroke-width=".4"/>`;
  }
  return `<svg viewBox="0 0 ${W} ${H}" width="${W * S}" height="${H * S}" preserveAspectRatio="none">${lines}</svg>`;
}

function draw() {
  fit();
  const c = $("canvas"), W = width();
  c.style.width = `${W * S}px`;
  c.style.height = `${H * S}px`;
  c.classList.toggle("previewing", !!state.preview);
  const bad = new Set(state.findings.map(f => f.box).filter(Boolean));
  const example = state.example ? `<img class="ex" src="${LAB.root}example/${state.look}/${encodeURIComponent(state.example)}" style="opacity:${state.preview ? state.mix : state.opacity}">` : "";
  const ours = state.preview ? `<img class="ours" src="data:image/png;base64,${state.preview}" style="opacity:${1 - state.mix}">` : "";
  c.innerHTML = (state.preview ? ours + example : example) + guides() + state.boxes.map((b, i) => `
    <div class="box ${b.kind} ${b.id === state.sel ? "sel" : ""} ${bad.has(b.id) ? "bad" : ""}" data-id="${b.id}"
         style="left:${b.x * S}px;top:${b.y * S}px;width:${b.w * S}px;height:${b.h * S}px;z-index:${i + 1}">
      <span class="tag">${label(b)}</span>
      ${b.id === state.sel ? '<span class="h nw"></span><span class="h ne"></span><span class="h sw"></span><span class="h se"></span>' : ""}
    </div>`).join("");
  side();
  footer();
}

function footer() {
  $("preview").hidden = !!state.preview;
  $("back").hidden = $("half").hidden = !state.preview;
  document.querySelector(".mix").hidden = !state.preview;
  $("opacity").closest("label").hidden = !!state.preview;
}

// --- checks while drawing ------------------------------------------------------------------------------------------

function warnings() {
  const found = [], W = width();
  const position = design().positions.find(p => p.role === state.position);
  if (position) {
    if (position.kind !== state.kind) found.push(["err", `Poziția „${position.role}” are layouturi de tip ${position.kind}: pagina trebuie să fie la fel.`]);
    const photos = state.boxes.filter(b => b.kind === "image").length;
    if (photos && !position.counts.includes(photos)) found.push(["warn", `Poziția are layouturi cu ${position.counts.join(", ")} poze; pentru ${photos} poze trebuie și varianta _v, fără text.`]);
  }
  for (const b of state.boxes) {
    const right = b.x + b.w, bottom = b.y + b.h;
    if (b.kind === "text" || b.kind === "contents") {
      if (b.x < SAFE - 0.01 || b.y < SAFE - 0.01 || right > W - SAFE + 0.01 || bottom > H - SAFE + 0.01)
        found.push(["err", `${b.id}: text în marginea de siguranță (12 mm)`]);
      if (state.kind === "spread" && b.x < PAGE + GUTTER - 0.01 && right > PAGE - GUTTER + 0.01)
        found.push(["err", `${b.id}: text în cotor`]);
    }
    if (b.kind === "image") {
      for (const [gap, edge] of [[b.x, "stânga"], [b.y, "sus"], [W - right, "dreapta"], [H - bottom, "jos"]])
        if (gap > 0.01 && gap < BLEED) found.push(["info", `${b.id}: la ${round(gap)} mm de margine (${edge}): se întinde până la margine și în bleed`]);
    }
    // a photograph past the page is cut at the edge when saved and runs into the bleed there, unsaid; anything else is lost past it
    if (b.kind !== "image" && (b.x < -0.01 || b.y < -0.01 || right > W + 0.01 || bottom > H + 0.01)) found.push(["err", `${b.id}: iese din pagină`]);
  }
  const texts = state.boxes.filter(b => b.kind === "text");
  texts.forEach((a, i) => texts.slice(i + 1).forEach(b => {
    if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) found.push(["warn", `${a.id} și ${b.id}: două texte unul peste altul`]);
  }));
  if (ruled()) {
    const edges = columnsNow().flat(), on = v => edges.some(e => Math.abs(e - v) <= 0.6) || [0, PAGE, W].some(e => Math.abs(e - v) <= 0.6);
    for (const b of state.boxes) {
      if (onColumns(b) && !(on(b.x) && on(b.x + b.w))) found.push(["warn", `${b.id}: nu stă pe coloane (Aliniază)`]);
      if (b.kind === "text" && b.color === "accent" && !RULES().accent.roles.includes(roleOf(b)))
        found.push(["warn", `${b.id}: culoarea dominantă e doar pentru titlu, intertitlu și letrină`]);
      if (b.kind === "text" && roleOf(b) === "text_serif" && b.align === "center") found.push(["warn", `${b.id}: textul lung nu se centrează`]);
    }
  }
  const slots = state.boxes.map(b => b.slot).filter(Boolean);
  for (const s of new Set(slots.filter((s, i) => slots.indexOf(s) !== i))) found.push(["err", `Locul „${s}” apare de două ori`]);
  return found;
}

// --- texts kept where our layouts allow them ----------------------------------------------------------------------

const isText = b => b.kind === "text" || b.kind === "contents";
const meets = (a, b) => Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x) > 0.01 && Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y) > 0.01;

function area(b) {
  // the room a text may take: inside the 12 mm margin, on the page where most of it stands, off the fold
  const W = width();
  if (state.kind !== "spread") return [SAFE, W - SAFE];
  return b.x + b.w / 2 < PAGE ? [SAFE, PAGE - GUTTER] : [PAGE + GUTTER, W - SAFE];
}

function inside(b) {
  // moved back inside whole when it fits there, made smaller when it does not
  const [low, high] = area(b), top = SAFE, bottom = H - SAFE;
  const down = v => Math.floor(v * 10 + 1e-6) / 10, up = v => Math.ceil(v * 10 - 1e-6) / 10;   // tenths that stay inside
  b.w = down(Math.min(b.w, high - low));
  b.h = down(Math.min(b.h, bottom - top));
  b.x = Math.min(up(Math.max(b.x, low)), down(high - b.w));
  b.y = Math.min(up(Math.max(b.y, top)), down(bottom - b.h));
}

function giveWay(b, other) {
  // out of another text the shortest way that stays inside; else smaller, up to the other's edge
  const [low, high] = area(b), gap = 1;
  const moves = [
    ["x", other.x - gap - b.w], ["x", other.x + other.w + gap],
    ["y", other.y - gap - b.h], ["y", other.y + other.h + gap]];
  const fits = ([k, v]) => k === "x" ? v >= low - 0.01 && v + b.w <= high + 0.01 : v >= SAFE - 0.01 && v + b.h <= H - SAFE + 0.01;
  const free = ([k, v]) => { const t = {...b, [k]: v}; return !state.boxes.some(o => o !== b && o !== other && isText(o) && meets(t, o)); };
  const options = moves.filter(fits).sort((p, q) => Math.abs(p[1] - b[p[0]]) - Math.abs(q[1] - b[q[0]]));
  const best = options.find(free) || options[0];
  if (best && Math.abs(best[1] - b[best[0]]) <= Math.max(b.w, b.h) / 2 + gap) { b[best[0]] = round(best[1]); return; }
  // no room to move: cut it back where it covers the other
  const across = Math.min(b.x + b.w, other.x + other.w) - Math.max(b.x, other.x);
  const down = Math.min(b.y + b.h, other.y + other.h) - Math.max(b.y, other.y);
  if (down <= across) {
    if (b.y < other.y) b.h = round(Math.max(other.y - gap - b.y, 3));
    else { const bottom = b.y + b.h; b.y = round(other.y + other.h + gap); b.h = round(Math.max(bottom - b.y, 3)); }
  } else {
    if (b.x < other.x) b.w = round(Math.max(other.x - gap - b.x, 4));
    else { const right = b.x + b.w; b.x = round(other.x + other.w + gap); b.w = round(Math.max(right - b.x, 4)); }
  }
}

function tidy(moved = null) {
  // after a box was moved, drawn or edited (moved), or for every text after a proposal or an opened layout (null)
  const order = moved ? [moved] : state.boxes.filter(isText).sort((a, b) => a.y - b.y || a.x - b.x);
  for (const b of order) {
    if (!isText(b)) continue;
    inside(b);
    for (let n = 0; n < 6; n++) {
      const other = state.boxes.find(o => o !== b && isText(o) && meets(b, o) && (moved || order.indexOf(o) < order.indexOf(b)));
      if (!other) break;
      giveWay(b, other);
      inside(b);
    }
  }
}

// --- the panel on the right ----------------------------------------------------------------------------------------

function field(name, labelText, value, type = "text", options = null) {
  if (options) return `<label>${labelText}<select data-f="${name}">${options.map(o => `<option value="${o}" ${String(o) === String(value ?? "") ? "selected" : ""}>${o || "—"}</option>`).join("")}</select></label>`;
  return `<label>${labelText}<input data-f="${name}" type="${type}" step="0.1" value="${value ?? ""}"></label>`;
}

function side() {
  const b = selected(), d = design();
  const colours = ["", ...Object.keys(d.colours)];
  let html = "";
  if (state.preview) {
    html += `<h2>Previzualizare</h2><div class="info">Pagina noastră, desenată de motorul revistei, peste exemplu. Glisorul de jos le amestecă.</div>`;
    html += state.findings.length ? state.findings.map(f => `<div class="err">${f.box ? f.box + ": " : ""}${f.message}</div>`).join("") : `<div class="ok">✓ Totul încape, nimic în margini sau în cotor</div>`;
    const fits = Object.entries(state.fits);
    if (fits.length) html += `<h2>Cât text a încăput</h2>` + fits.map(([id, n]) => `<div class="info">${id}: ${n} caractere</div>`).join("");
  }
  if (b) {
    html += `<h2>${KIND_NAMES[b.kind] || b.kind} · ${b.id}</h2>`;
    html += `<div class="row">${["x", "y", "w", "h"].map(k => field(k, `${k} mm`, b[k], "number")).join("")}</div>`;
    if (ruled() && onColumns(b)) html += b.grid
      ? `<div class="ok">Pe coloanele ${b.grid.cols[0]}–${b.grid.cols[1]}${b.grid.edges?.length ? `, până la marginea paginii (${b.grid.edges.map(e => e === "left" ? "stânga" : "dreapta").join(", ")})` : ""}</div>`
      : `<div class="warn">Nu stă pe coloane: „Aliniază” (sau previzualizarea, cu lipirea pornită) o pune pe cele mai apropiate.</div>`;
    if (ruled() && b.kind === "text") html += `<div class="info">Rolul: ${roleOf(b) ? state.data.roles[roleOf(b)] : "în afara rolurilor"}${FREE.has(roleOf(b)) ? " · așezat liber, în afara grilei" : ""}</div>`;
    if (b.kind === "image") {
      html += `<div class="row two">${field("slot", "Locul", b.slot)}${field("weight", "Greutate", b.weight || 1, "text", [1, 2, 3])}</div>`;
    }
    if (b.kind === "text") {
      html += `<div class="row two">${field("slot", "Locul", b.slot)}${field("style", "Stilul", b.style, "text", d.styles)}</div>`;
      if (b.style === "caption" && !b.slot.startsWith("tip")) {
        // a caption belongs to a photograph: it then shows the customer's words for that photo, or ours
        const own = b.slot.startsWith("caption_") ? b.slot.slice(8) : "";
        const free = state.boxes.filter(o => o.kind === "image" && (o.slot === own || !state.boxes.some(t => t !== b && t.slot === "caption_" + o.slot))).map(o => o.slot);
        html += `<div class="row one">${field("of_photo", "Legenda pozei", free.includes(own) ? own : "", "text", ["", ...free])}</div>`;
        html += `<div class="info">${free.includes(own) ? `Arată cuvintele clientului pentru poza ${own} sau subtitlul propus de noi pentru ea.` : "Nelegată de o poză: un text mic oarecare. Alege poza ca să fie subtitlul ei."}</div>`;
      }
      html += `<div class="row two">${field("align", "Aliniere", b.align || "", "text", ALIGN)}${field("color", "Culoare", b.color || "", "text", colours)}</div>`;
      html += `<div class="row one">${field("lines_up", "Aliniată la poză", {top: "sus", bottom: "jos", none: "nu"}[b.lines_up] || "", "text", ["", "sus", "jos", "nu"])}</div>`;
      if (!["body", "caption"].includes(b.style))
        html += `<div class="row one">${field("uppercase", "Litere", b.uppercase ? "majuscule" : "cum e scris", "text", ["cum e scris", "majuscule"])}</div>`;
      if (["feature_headline", "chapter_title", "quote"].includes(b.style))
        html += `<div class="row one">${field("font", `Fontul (al stilului: ${d.fonts[b.style]})`, b.font || "", "text", ["", ...d.faces])}</div>`;
      html += `<div class="row">${field("max_lines", "Rânduri", b.max_lines, "number")}${field("columns", "Coloane", b.columns || 1, "number")}${field("subheads", "Subtitluri", b.subheads || 0, "number")}${field("capacity", "Caractere", b.capacity || "", "number")}</div>`;
      if (b.style === "body")
        html += `<div class="row one">${field("subheads_upper", "Subtitluri", b.subheads_upper ? "majuscule" : "ca în sursă", "text", ["ca în sursă", "majuscule"])}</div>`;
      html += `<div class="row two">${field("size_min", "Mărime min pt", b.size_pt?.[0] ?? "", "number")}${field("size_max", "Mărime max pt", b.size_pt?.[1] ?? "", "number")}</div>`;
      if (b.lines_seen) html += `<div class="info">În exemplu: ${b.lines_seen} rânduri, la ${b.line_mm} mm unul de altul. Stilul (italic sau drept, regular sau bold) se verifică din ochi.</div>`;
    }
    if (["tip", "circle", "rule", "rect"].includes(b.kind)) html += `<div class="row two">${field("color", "Culoare", b.color || "", "text", colours)}</div>`;
    if (b.kind === "tip" && !b.parts) {
      html += `<div class="row two">${field("text_lines", "Rânduri sfat", b.text_lines ?? 6, "number")}</div>`;
      html += `<div class="info">Titlul e „GOOD TO KNOW”, mare și cu majuscule, pe un rând, iar sfatul are mărimea intertitlurilor: așa în toate revistele.</div>`;
    }
    if (b.kind === "contents") html += `<div class="row">${field("numbers", "Numere", b.numbers || "right", "text", ["right", "left", "only"])}${field("first", "De la rândul", b.first ?? 0, "number")}${field("count", "Câte", b.count ?? "", "number")}</div>`;
    if (b.kind === "art") html += `<div class="row one">${field("src", "Accesoriul", b.src, "text", d.art)}</div>`;
    html += `<div class="buttons"><button class="quiet" data-a="up">↑ deasupra</button><button class="quiet" data-a="down">↓ dedesubt</button>
             <button class="quiet" data-a="copy">Dublează</button><button class="quiet" data-a="delete">Șterge</button></div>`;
    html += `<div class="info">Săgețile mută cu 1 mm, cu Shift cu 0,1 mm. Alt la tras: fără lipire. Un text ajuns în margine, în cotor sau peste alt text e împins singur înapoi.</div>`;
  } else if (!state.preview) {
    html += `<h2>Cum se lucrează</h2><div class="info">Alege o casetă din stânga și trage-o peste exemplu, sau apasă „Propune casetele”.
             Ordinea din listă e ordinea în adâncime: ce e mai jos în listă stă deasupra.</div>`;
  }
  const warn = warnings();
  html += `<h2>Avertismente</h2>` + (warn.length ? warn.map(([c, m]) => `<div class="${c}">${c === "info" ? "" : "⚠ "}${m}</div>`).join("") : `<div class="ok">✓ Nimic de semnalat</div>`);
  const position = d.positions.find(p => p.role === state.position);
  if (position) html += `<h2>Poziția</h2><div class="info">${position.role} (${position.part}), ${position.kind}, preferă ${position.photos} poze; layouturi pentru ${position.counts.join(", ")} poze.</div>`;
  html += `<h2>Casetele (${state.boxes.length}), de jos în sus</h2><div class="list">${state.boxes.map(o =>
    `<div data-pick="${o.id}" class="${o.id === state.sel ? "on" : ""}"><span>${label(o)}</span><small>${KIND_NAMES[o.kind] || o.kind}</small></div>`).join("")}</div>`;
  html += `<h2>Ciorna</h2><div class="row one">${field("title", "Numele din admin", state.title)}</div>
           <label style="display:block">Ce contează<textarea id="note">${state.note || ""}</textarea></label>`;
  $("side").innerHTML = html;
  $("side").querySelectorAll("[data-f]").forEach(input => input.onchange = () => edit(input.dataset.f, input.value));
  $("side").querySelectorAll("[data-pick]").forEach(row => row.onclick = () => { state.sel = row.dataset.pick; draw(); });
  $("side").querySelectorAll("[data-a]").forEach(button => button.onclick = () => act(button.dataset.a));
  const note = $("note");
  if (note) note.oninput = () => { state.note = note.value; };
}

function edit(name, value) {
  if (name === "title") { state.title = value; return; }
  const b = selected();
  if (!b) return;
  remember();
  if (["x", "y", "w", "h"].includes(name)) {
    b[name] = round(Math.max(name === "w" || name === "h" ? 1 : -50, Number(value)));
    if (name === "x" || name === "w") delete b.grid;
    if ((b.kind === "tip" || b.kind === "circle") && (name === "w" || name === "h")) b.w = b.h = b[name];
  } else if (name === "size_min" || name === "size_max") {
    const range = b.size_pt ? [...b.size_pt] : ["", ""];
    range[name === "size_min" ? 0 : 1] = value === "" ? "" : Number(value);
    b.size_pt = range[0] !== "" && range[1] !== "" ? range : undefined;
  } else if (name === "lines_up") {
    // sus: the capitals of its first line on the box's top edge; jos: its last line on the bottom edge; nu: neither, and
    // the alignment leaves it so; empty: the alignment decides
    b.lines_up = {sus: "top", jos: "bottom", nu: "none"}[value];
  } else if (name === "uppercase") {
    b.uppercase = value === "majuscule" || undefined;
  } else if (name === "subheads_upper") {
    b.subheads_upper = value === "majuscule" || undefined;
  } else if (["max_lines", "columns", "subheads", "capacity", "weight", "first", "count", "text_lines"].includes(name)) {
    b[name] = value === "" ? undefined : Number(value);
    // as many lines as asked: the box grows to hold them at the text's largest size (it never shrinks here)
    const [largest, leading] = (design().sizes || {})[b.style] || [];
    if (name === "max_lines" && b.kind === "text" && largest && b.max_lines >= 1 && b.max_lines <= 20) {
      const size = b.size_pt?.[1] || largest;
      b.h = round(Math.max(b.h, b.max_lines * size * leading * 0.3528 + 1));
    }
  } else if (name === "of_photo") {
    b.slot = unique(value ? "caption_" + value : "caption", "slot", b);
    b.id = unique(b.slot, "id", b);
    state.sel = b.id;
  } else if (name === "slot") {
    b.slot = value.trim();
    b.id = unique(b.slot, "id", b);
    state.sel = b.id;
  } else {
    b[name] = value || undefined;
  }
  tidy(b);
  draw();
}

function act(action) {
  const b = selected();
  if (!b) return;
  remember();
  const i = state.boxes.indexOf(b);
  if (action === "up" && i < state.boxes.length - 1) state.boxes.splice(i + 1, 0, state.boxes.splice(i, 1)[0]);
  if (action === "down" && i > 0) state.boxes.splice(i - 1, 0, state.boxes.splice(i, 1)[0]);
  if (action === "delete") { state.boxes.splice(i, 1); state.sel = null; }
  if (action === "copy") {
    const copy = {...structuredClone(b), x: b.x + 5, y: b.y + 5};
    delete copy.grid;
    if (copy.slot) copy.slot = unique(copy.slot, "slot");
    copy.id = unique(copy.slot || b.id);
    state.boxes.push(copy);
    tidy(copy);
    state.sel = copy.id;
  }
  draw();
}

// --- the mouse and the keys ----------------------------------------------------------------------------------------

function targets(except) {
  const W = width(), xs = [0, W, SAFE, W - SAFE], ys = [0, H, SAFE, H - SAFE];
  if (state.kind === "spread") xs.push(PAGE, PAGE - GUTTER, PAGE + GUTTER, PAGE + SAFE, PAGE - SAFE);
  if (ruled()) {
    for (const [l, r] of columnsNow()) xs.push(l, r);
    ys.push(RULES().type_area.top_mm, H - RULES().type_area.bottom_mm);
  } else {
    const grid = design().grid, col = (PAGE - 2 * grid.margin_mm - (grid.columns - 1) * grid.gap_mm) / grid.columns;
    for (const p of state.kind === "spread" ? [0, PAGE] : [0])
      for (let i = 0; i < grid.columns; i++) { const x = p + grid.margin_mm + i * (col + grid.gap_mm); xs.push(x, x + col); }
  }
  for (const o of state.boxes) if (o !== except) { xs.push(o.x, o.x + o.w); ys.push(o.y, o.y + o.h); }
  return {xs, ys};
}
function snapped(value, list) {
  let best = value, gap = SNAP;
  for (const t of list) if (Math.abs(t - value) < gap) { gap = Math.abs(t - value); best = t; }
  return best;
}

function mm(event) {
  const r = $("canvas").getBoundingClientRect();
  return [(event.clientX - r.left) / S, (event.clientY - r.top) / S];
}

$("canvas").addEventListener("mousedown", event => {
  if (state.preview || event.button !== 0) return;
  const [x0, y0] = mm(event);
  let el = event.target.closest(".box");
  const free = !state.snap || event.altKey;
  const onHandle = event.target.classList.contains("h");
  if (el && (!state.tool || onHandle)) {            // a corner of the chosen box is always for resizing it
    if (state.tool) { state.tool = null; tools(); }
    const b = state.boxes.find(o => o.id === el.dataset.id), handle = onHandle ? [...event.target.classList].find(c => c.length === 2) : null;
    const start = {...b}, t = targets(b);
    let moved = false;
    remember();
    if (state.sel !== b.id) {                       // chosen now: drawn again with its corners, then dragged as it is on screen
      state.sel = b.id;
      draw();
      el = $("canvas").querySelector(`.box[data-id="${CSS.escape(b.id)}"]`);
    }
    const move = m => {
      const [x, y] = mm(m), dx = x - x0, dy = y - y0;
      if (!moved && Math.abs(dx) + Math.abs(dy) < 0.3) return;
      moved = true;
      if (!handle) {
        let nx = start.x + dx, ny = start.y + dy;
        if (!(free || m.altKey)) {
          const sx = snapped(nx, t.xs), sr = snapped(nx + b.w, t.xs);
          nx = sx !== nx ? sx : sr !== nx + b.w ? sr - b.w : nx;
          const sy = snapped(ny, t.ys), sb = snapped(ny + b.h, t.ys);
          ny = sy !== ny ? sy : sb !== ny + b.h ? sb - b.h : ny;
        }
        b.x = round(nx); b.y = round(ny);
      } else {
        let left = start.x, top = start.y, right = start.x + start.w, bottom = start.y + start.h;
        if (handle.includes("w")) left += dx; else right += dx;
        if (handle.includes("n")) top += dy; else bottom += dy;
        if (!(free || m.altKey)) { left = snapped(left, t.xs); right = snapped(right, t.xs); top = snapped(top, t.ys); bottom = snapped(bottom, t.ys); }
        if (b.kind === "tip" || b.kind === "circle") { const side = Math.max(right - left, bottom - top); right = left + side; bottom = top + side; }
        b.x = round(Math.min(left, right)); b.y = round(Math.min(top, bottom));
        b.w = round(Math.max(Math.abs(right - left), 2)); b.h = round(Math.max(Math.abs(bottom - top), 2));
      }
      Object.assign(el.style, {left: `${b.x * S}px`, top: `${b.y * S}px`, width: `${b.w * S}px`, height: `${b.h * S}px`});
    };
    const up = () => { removeEventListener("mousemove", move); removeEventListener("mouseup", up); if (!moved) state.history.pop(); else { delete b.grid; tidy(b); } draw(); };
    addEventListener("mousemove", move);
    addEventListener("mouseup", up);
    event.preventDefault();
    return;
  }
  if (!state.tool) { state.sel = null; draw(); return; }
  // a new box, drawn with the tool chosen on the left
  const ghost = document.createElement("div");
  ghost.className = "drawing";
  $("canvas").appendChild(ghost);
  const t = targets(null);
  let rect = [x0, y0, x0, y0], m_shift = event.shiftKey;
  const move = m => {
    const [x, y] = mm(m);
    m_shift = m.shiftKey;
    rect = [x0, y0, x, y];
    if (!(free || m.altKey)) rect = [snapped(x0, t.xs), snapped(y0, t.ys), snapped(x, t.xs), snapped(y, t.ys)];
    const [l, tp, r, b] = [Math.min(rect[0], rect[2]), Math.min(rect[1], rect[3]), Math.max(rect[0], rect[2]), Math.max(rect[1], rect[3])];
    Object.assign(ghost.style, {left: `${l * S}px`, top: `${tp * S}px`, width: `${(r - l) * S}px`, height: `${(b - tp) * S}px`});
  };
  const up = () => {
    removeEventListener("mousemove", move);
    removeEventListener("mouseup", up);
    const [l, tp, r, b] = [Math.min(rect[0], rect[2]), Math.min(rect[1], rect[3]), Math.max(rect[0], rect[2]), Math.max(rect[1], rect[3])];
    ghost.remove();
    if (r - l < 2 && b - tp < 2) {                 // a click, not a box drawn: choose what is there
      const under = el && state.boxes.find(o => o.id === el.dataset.id);
      state.tool = null;
      state.sel = under ? under.id : null;
      tools(); draw();
      return;
    }
    remember();
    const box = create(state.tool, l, tp, Math.max(r - l, 4), Math.max(b - tp, 4));
    state.boxes.push(box);
    tidy(box);
    state.sel = box.id;
    if (!m_shift) { state.tool = null; tools(); }   // one box at a time; with Shift held the tool stays for the next one
    draw();
  };
  addEventListener("mousemove", move);
  addEventListener("mouseup", up);
  event.preventDefault();
});

addEventListener("keydown", event => {
  if (["INPUT", "SELECT", "TEXTAREA"].includes(event.target.tagName)) return;
  const ctrl = event.ctrlKey || event.metaKey;
  if (ctrl && event.key.toLowerCase() === "z") { event.shiftKey ? redo() : undo(); event.preventDefault(); return; }
  if (ctrl && event.key.toLowerCase() === "y") { redo(); event.preventDefault(); return; }
  if (event.key === "Escape") { state.tool = null; state.sel = null; tools(); draw(); return; }
  const b = selected();
  if (!b || state.preview) return;
  if (ctrl && event.key.toLowerCase() === "d") { act("copy"); event.preventDefault(); return; }
  if (event.key === "Delete" || event.key === "Backspace") { act("delete"); event.preventDefault(); return; }
  const step = event.shiftKey ? 0.1 : 1;
  const d = {ArrowLeft: ["x", -step], ArrowRight: ["x", step], ArrowUp: ["y", -step], ArrowDown: ["y", step]}[event.key];
  if (d) {
    if (!event.repeat) remember();
    b[d[0]] = round(b[d[0]] + d[1]);
    if (d[0] === "x") delete b.grid;          // off its columns until it is aligned again
    tidy(b);
    draw();
    event.preventDefault();
  }
});

// --- choices at the top --------------------------------------------------------------------------------------------

function tools() {
  $("tools").innerHTML = TOOLS.map(([group, list]) => `<h2>${group}</h2>` + list.map(([key, text, base]) =>
    `<button data-tool="${key}" data-kind="${base.kind}" class="${state.tool === key ? "on" : ""}">${text}</button>`).join("")).join("") +
    `<h2>Taste</h2><div class="info">Alegi o casetă, apoi o tragi pe pagină: una o dată, mai multe cu Shift ținut.<br>Esc: renunță<br>Clic pe o casetă: o alegi<br>Ctrl+Z / Ctrl+Y<br>Ctrl+D: dublează<br>Delete: șterge</div>`;
  $("tools").querySelectorAll("[data-tool]").forEach(button => button.onclick = () => {
    state.tool = state.tool === button.dataset.tool ? null : button.dataset.tool;
    tools();
  });
}

function options(select, list, value) {
  select.innerHTML = list.map(([v, text]) => `<option value="${v}" ${v === value ? "selected" : ""}>${text}</option>`).join("");
}

function choices() {
  const data = state.data;
  options($("look"), data.collections.map(c => [c.slug, c.name]), state.look);
  const positions = design().positions.filter(p => p.kind === state.kind);
  options($("position"), [["", "—"], ...positions.map(p => [p.role, `${p.role} (${p.part})`])], state.position);
  const examples = data.examples[state.look] || [];
  // an example with a layout already saved from it has a green tick after its name
  const made = new Set(data.drafts.filter(d => d.made && d.collection === state.look).map(d => d.example));
  options($("example"), [["", examples.length ? "—" : "niciunul încă"], ...examples.map(n => [n, made.has(n) ? `${n}  ✅` : n])], state.example);
  options($("open"), [["", "—"], ...data.drafts.filter(d => d.design === state.design).map(d => [`draft:${d.name}`, `ciornă: ${d.name}`]),
                      ...design().layouts.map(id => [`layout:${id}`, id.replace(state.design + "_", "")])], "");
  $("kind").value = state.kind;
  $("name").value = state.name;
}

$("look").onchange = () => {
  state.look = $("look").value;
  state.design = state.data.collections.find(c => c.slug === state.look).design;
  state.example = (state.data.examples[state.look] || [])[0] || "";
  state.position = "";
  choices(); draw();
};
$("kind").onchange = () => { state.kind = $("kind").value; state.position = ""; choices(); draw(); };
$("position").onchange = () => { state.position = $("position").value; draw(); };
$("example").onchange = () => { state.example = $("example").value; draw(); };
$("opacity").oninput = () => { state.opacity = Number($("opacity").value); const ex = document.querySelector("#canvas .ex"); if (ex) ex.style.opacity = state.opacity; };
$("mix").oninput = () => {
  state.mix = Number($("mix").value);
  const ex = document.querySelector("#canvas .ex"), ours = document.querySelector("#canvas .ours");
  if (ex) ex.style.opacity = state.mix;
  if (ours) ours.style.opacity = 1 - state.mix;
};
$("half").onclick = () => { state.mix = 0.5; $("mix").value = 0.5; draw(); };
$("guides").onchange = () => { state.guides = $("guides").checked; draw(); };
$("snap").onchange = () => { state.snap = $("snap").checked; };
// a name as typed: capitals made small, a dash, a dot or a space made _, other signs left out (02-Country is 02_country)
const named = typed => typed.trim().toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[\s.-]+/g, "_").replace(/[^a-z0-9_]/g, "").replace(/^_+|_+$/g, "").slice(0, 41);
$("name").oninput = () => { state.name = named($("name").value); };
$("name").onchange = () => { $("name").value = state.name; };       // the name shown as it is saved
$("new").onclick = () => { remember(); state.boxes = []; state.sel = null; state.name = ""; state.title = ""; state.note = ""; state.preview = null; state.findings = []; choices(); draw(); };

$("upload").onchange = async () => {
  const file = $("upload").files[0];
  if (!file) return;
  const form = new FormData();
  form.append("picture", file);
  try {
    const {name} = await call(`${LAB.root}example/${state.look}/`, {method: "POST", body: form});
    (state.data.examples[state.look] ||= []).push(name);
    state.example = name;
    toast(`Exemplul e salvat în docs/exemple/${state.look}/${name}.`);
    choices(); draw();
  } catch (e) { toast(e.message); }
  $("upload").value = "";
};

$("open").onchange = async () => {
  const [type, name] = $("open").value.split(/:(.*)/s);
  if (!name) return;
  try {
    const data = type === "draft" ? await call(`${LAB.root}draft/${state.design}/${name}.json`) : await call(`${LAB.root}layout/${name}.json`);
    remember();
    state.boxes = data.boxes;
    state.kind = data.kind;
    state.name = type === "draft" ? name : (data.name || "");
    state.note = data.note || "";
    state.position = data.position || state.position;
    if (data.example) state.example = data.example;
    state.preview = null; state.findings = []; state.sel = null;
    choices(); draw();
    toast(type === "draft" ? `Ciorna ${name} e deschisă.` : `Layoutul ${name} e deschis: salvat, devine o ciornă; layoutul rămâne cum e.`);
  } catch (e) { toast(e.message); }
};

$("propose").onclick = async () => {
  if (!state.example) { toast("Alege sau încarcă întâi exemplul."); return; }
  $("propose").disabled = true;
  try {
    const {boxes} = await call(`${LAB.root}propose/${state.look}/${encodeURIComponent(state.example)}?kind=${state.kind}`, {method: "POST"});
    remember();
    state.boxes = boxes;
    tidy();
    state.sel = null; state.preview = null; state.findings = [];
    draw();
    toast(`${boxes.length} casete propuse. Verifică stilul fiecărui text, ce stă peste ce și ce lipsește. Ctrl+Z le scoate.`, true);
  } catch (e) { toast(e.message); }
  $("propose").disabled = false;
};

function spec() {
  return {design: state.design, kind: state.kind, look: state.look, name: state.name || "draft", title: state.title, note: state.note,
          example: state.example, position: state.position, boxes: state.boxes};
}

// Forced alignment: the rules of a proposal on the boxes as drawn. By the button, and before a preview or a save while
// lipire is on; the boxes move on the page, so what is saved is what is seen (and Ctrl+Z takes it back).
async function align(said) {
  if (!state.boxes.length) return;
  const {boxes} = await call(`${LAB.root}align/`, {method: "POST", body: JSON.stringify(spec())});
  const moved = boxes.filter((b, i) => ["x", "y", "w", "h"].some(k => Math.abs(b[k] - state.boxes[i][k]) > 0.01)).length;
  if (moved) { remember(); state.boxes = boxes; draw(); }
  if (said) toast(moved ? `Am aliniat ${moved === 1 ? "o casetă" : `${moved} casete`}.` : "Totul era deja aliniat.", true);
}
$("align").onclick = () => align(true).catch(e => toast(e.message, true));

$("preview").onclick = async () => {
  if (!state.boxes.length) { toast("Nu e nicio casetă de desenat."); return; }
  if (state.snap) await align(false).catch(() => {});
  $("preview").disabled = true;
  toast("Desenăm pagina… prima dată durează mai mult.");
  try {
    const data = await call(`${LAB.root}preview/`, {method: "POST", body: JSON.stringify(spec())});
    state.preview = data.image; state.findings = data.findings; state.fits = data.fits;
    state.sel = null;
    $("toast").hidden = true;
    draw();
  } catch (e) { toast(e.message, true); }
  $("preview").disabled = false;
};
$("back").onclick = () => { state.preview = null; draw(); };

$("save").onclick = async () => {
  state.name = named($("name").value); $("name").value = state.name;
  if (!/^[a-z0-9][a-z0-9_]{0,40}$/.test(state.name)) { toast("Dă-i ciornei un nume: litere mici, cifre și _, de exemplu 01_aisle sau wedding_passion."); $("name").focus(); return; }
  try {
    if (state.snap) await align(false);
    const {saved} = await call(`${LAB.root}save/`, {method: "POST", body: JSON.stringify(spec())});
    state.data.drafts = state.data.drafts.filter(d => !(d.design === state.design && d.name === state.name));
    state.data.drafts.push({design: state.design, name: state.name, collection: state.look, example: state.example, made: true});
    choices();
    toast(`Ciorna e salvată în ${saved}. Nu intră în reviste până nu e finalizată.`, true);
  } catch (e) { toast(e.message, true); }
};

addEventListener("resize", () => draw());

(async function start() {
  state.data = await call(LAB.designs);
  const first = state.data.collections.find(c => c.slug === "wedding") || state.data.collections[0];
  state.look = first.slug;
  state.design = first.design;
  state.example = (state.data.examples[state.look] || [])[0] || "";
  tools(); choices(); draw();
})().catch(e => toast(e.message, true));
