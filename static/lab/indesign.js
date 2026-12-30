// The magazine's rules and a collection's type, set as in a desktop publishing workspace: a menu bar, a spread with its
// guides (margins magenta, columns violet, the baseline grid light blue), the Paragraph Styles, Character Styles and
// Swatches panels, the style options dialogs with their pages on the left, Preview, Cancel and OK, and the preflight
// of the layouts at the foot of the document. The general rules: File > Document Setup, Layout > Margins and Columns,
// Layout > Numbering & Section Options, Edit > Preferences. Saved in editorial_templates/rules.json and
// looks/<look>/typography.json (apps/lab/ruled.py); what is imposed by the rules shows, greyed, where it would be set.
"use strict";

(() => {      // its own scope: nothing here can clash with the names of lab.js

const ID = {open: false, T: null, own: false, R: null, guides: true, grid: true, image: "", previewing: false, sel: "text_serif",
            tab: "para", audit: null, dialog: null};
const clone = o => JSON.parse(JSON.stringify(o));
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const fixed = (v, d = 2) => v == null || v === "" || Number.isNaN(v) ? "" : String(+Number(v).toFixed(d));
const PTMM = 25.4 / 72;

// --- fonts: the files installed, as families and their styles -----------------------------------------------------
const spaced = name => name.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/([A-Z]+)([A-Z][a-z])/g, "$1 $2");
function fontsByFamily() {
  const out = {};
  for (const file of state.data.fonts) {
    const cut = file.lastIndexOf("-");
    const family = cut > 0 ? file.slice(0, cut) : file, style = cut > 0 ? file.slice(cut + 1) : "Regular";
    (out[family] = out[family] || []).push({file, style});
  }
  return out;
}
const familyOf = file => { if (!file) return ""; const cut = file.lastIndexOf("-"); return cut > 0 ? file.slice(0, cut) : file; };
const fontName = file => file ? `${spaced(familyOf(file))} ${spaced(file.slice(familyOf(file).length + 1) || "Regular")}` : "";

// --- the roles: the paragraph styles and the character style -------------------------------------------------------
const PARA = ["text_serif", "text_light", "title_serif", "title_light", "subtitle", "crosshead", "caption"];
const NEXT = {title_serif: "subtitle", subtitle: "text_serif", crosshead: "text_serif"};
const GRIDDED = new Set(["text_serif", "crosshead"]);
const roleName = role => state.data.roles[role] || role;

// --- the workspace ----------------------------------------------------------------------------------------------------
const MENUS = {
  File: [["Document Setup…", "Ctrl+Alt+P", () => documentSetup()], "-", ["Close", "Ctrl+W", () => closeWorkspace()]],
  Edit: [["Undo", "Ctrl+Z"], ["Redo", "Shift+Ctrl+Z"], "-",
         ["Preferences", "", null, [["General…", "Ctrl+K", () => preferences("General")], "-", ["Composition…", "", () => preferences("Composition")],
                                    ["Units & Increments…", "", () => preferences("Units & Increments")], ["Grids…", "", () => preferences("Grids")],
                                    ["Guides & Pasteboard…", "", () => preferences("Guides & Pasteboard")]]]],
  Layout: [["Pages", ""], ["Margins and Columns…", "", () => marginsAndColumns()], ["Ruler Guides…", ""], ["Create Guides…", ""], "-",
           ["Numbering & Section Options…", "", () => numbering()]],
  Type: [["Font", ""], ["Size", ""], "-", ["Character", "Ctrl+T"], ["Paragraph", "Ctrl+Alt+T"], "-",
         ["Character Styles", "Shift+F11", () => panelTab("char")], ["Paragraph Styles", "F11", () => panelTab("para")]],
  Object: [["Object Styles…", ""], ["Text Frame Options…", "Ctrl+B"]],
  Table: [["Create Table…", "Ctrl+Alt+Shift+T"]],
  View: [["Fit Spread in Window", "Alt+Ctrl+0", () => drawDocument()], "-",
         ["Grids & Guides", "", null, [["Hide Guides", "Ctrl+;", () => { ID.guides = !ID.guides; drawDocument(); }, () => ID.guides ? "Hide Guides" : "Show Guides"],
                                       ["Hide Baseline Grid", "Ctrl+Alt+'", () => { ID.grid = !ID.grid; drawDocument(); }, () => ID.grid ? "Hide Baseline Grid" : "Show Baseline Grid"]]]],
  Window: [["Paragraph Styles", "F11", () => panelTab("para")], ["Character Styles", "Shift+F11", () => panelTab("char")],
           ["Swatches", "F5", () => $("id_swatches").scrollIntoView()], "-", ["Output", "", null, [["Preflight", "Alt+Shift+Ctrl+F", () => preflight()]]]],
  Help: [["Help…", "F1"]],
};

function workspace() {
  if ($("idw")) return;
  const w = document.createElement("section");
  w.id = "idw";
  w.hidden = true;
  w.innerHTML = `
    <div class="id-menubar"><span class="id-app" aria-hidden="true"></span>${Object.keys(MENUS).map(m => `<div class="id-menu" data-menu="${m}">${m}</div>`).join("")}
      <span class="grow"></span><span id="id_where" class="id-where"></span><button class="id-x" id="id_close" title="Înapoi la laborator">✕</button></div>
    <div class="id-body">
      <div class="id-docwin">
        <div class="id-tabs"><div class="id-doctab"><span id="id_doctitle"></span><span class="id-tabx" id="id_tabx">×</span></div></div>
        <div class="id-pasteboard" id="id_board"></div>
        <div class="id-status"><span class="id-zoom">Fit</span><span class="id-page">1</span><span class="id-sep"></span>
          <button class="id-pf" id="id_pf"><i></i><span>…</span></button><span class="grow"></span><span id="id_preview_note"></span></div>
      </div>
      <div class="id-dock">
        <div class="id-panel">
          <div class="id-ptabs"><span data-tab="char">Character Styles</span><span data-tab="para">Paragraph Styles</span><span class="grow"></span><span class="id-pmenu">≡</span></div>
          <div class="id-pbody" id="id_styles"></div>
          <div class="id-pfoot"><span class="id-curstyle" id="id_cur"></span><span class="grow"></span>
            <i class="id-ico" title="Create new style group">▭</i><i class="id-ico" title="Clear overrides">¶ˣ</i><i class="id-ico" title="Create new style">＋</i><i class="id-ico" title="Delete selected style/groups">🗑</i></div>
        </div>
        <div class="id-panel" id="id_swatches">
          <div class="id-ptabs"><span class="on">Swatches</span><span class="grow"></span><span class="id-pmenu">≡</span></div>
          <div class="id-swtools"><span class="id-fillstroke"><i></i><b></b></span><span>Tint: 100 %</span></div>
          <div class="id-pbody" id="id_swlist"></div>
        </div>
      </div>
    </div>
    <div class="id-menudrop" id="id_drop" hidden></div>
    <div class="id-modal" id="id_modal" hidden></div>`;
  document.body.appendChild(w);
  $("id_close").onclick = closeWorkspace;
  $("id_tabx").onclick = closeWorkspace;
  $("id_pf").onclick = () => preflight();
  w.querySelectorAll(".id-ptabs [data-tab]").forEach(t => { t.onclick = () => panelTab(t.dataset.tab); });
  w.querySelectorAll(".id-menu").forEach(m => {
    m.onclick = event => { event.stopPropagation(); openMenu(m); };
    m.onmouseenter = () => { if (!$("id_drop").hidden && ID.menu !== m) openMenu(m); };
  });
  w.addEventListener("click", () => closeMenu());
  addEventListener("resize", () => { if (ID.open) drawDocument(); });
  // while the workspace is open the lab's keys are not the lab's
  addEventListener("keydown", event => {
    if (!ID.open) return;
    event.stopImmediatePropagation();
    if (event.key === "Escape") { if (!$("id_drop").hidden) closeMenu(); else if (ID.dialog) ID.dialog.cancel(); else closeWorkspace(); }
    if (event.key === "Enter" && ID.dialog && event.target.tagName !== "TEXTAREA") { event.preventDefault(); event.target.blur?.(); ID.dialog.ok(); }
    if (event.key === "F11" && !ID.dialog) { event.preventDefault(); panelTab(event.shiftKey ? "char" : "para"); }
  }, true);
}

function menuItems(items) {
  return items.map((item, i) => {
    if (item === "-") return `<div class="id-msep"></div>`;
    const [text, keys, act, sub, name] = item;
    const label = name ? name() : text;
    return `<div class="id-mi ${act || sub ? "" : "off"} ${sub ? "sub" : ""}" data-i="${i}"><span>${esc(label)}</span><kbd>${esc(keys)}</kbd>${sub ? `<span class="id-arrow">▸</span><div class="id-submenu">${menuItems(sub)}</div>` : ""}</div>`;
  }).join("");
}

function openMenu(m) {
  const drop = $("id_drop"), items = MENUS[m.dataset.menu];
  ID.menu = m;
  document.querySelectorAll(".id-menu").forEach(x => x.classList.toggle("on", x === m));
  drop.innerHTML = menuItems(items);
  const box = m.getBoundingClientRect();
  drop.style.left = `${box.left}px`;
  drop.style.top = `${box.bottom}px`;
  drop.hidden = false;
  const wire = (root, list) => root.querySelectorAll(":scope > .id-mi").forEach(el => {
    const item = list[Number(el.dataset.i)];
    if (item[3]) wire(el.querySelector(".id-submenu"), item[3]);
    el.onclick = event => { event.stopPropagation(); if (item[2]) { closeMenu(); item[2](); } };
  });
  wire(drop, items);
}
function closeMenu() {
  $("id_drop").hidden = true;
  ID.menu = null;
  document.querySelectorAll(".id-menu").forEach(x => x.classList.remove("on"));
}

async function openWorkspace(then) {
  workspace();
  const c = collection();
  ID.R = clone(RULES());
  try {
    const {typography, own} = await call(`${LAB.root}collection/${state.look}/`);
    Object.assign(ID, {T: typography, own, image: "", previewing: false});
  } catch (e) { toast(e.message, true); return; }
  ID.open = true;
  $("idw").hidden = false;
  $("id_where").textContent = `Colecția: ${c.name}`;
  $("id_doctitle").textContent = `${c.name}.indd @ Fit`;
  panelTab(ID.tab);
  swatches();
  drawDocument();
  specimen();
  runPreflight();
  if (!ID.own) toast(`${c.name} nu e încă pe reguli: am pornit de la fonturile de azi ale designului ei. Un OK într-un stil o trece pe reguli.`, true);
  then?.();
}
function closeWorkspace() {
  if (ID.dialog) ID.dialog.close();
  ID.open = false;
  $("idw").hidden = true;
  draw();
}

// --- the document: a spread with its guides; the specimen on the right-hand page -------------------------------------
function stepMm(T = ID.T) {
  const s = T?.text_serif;
  const size = s?.size_pt?.[1] || 9, lead = s?.leading || 1.3333;
  return size * lead * PTMM;
}

function drawDocument() {
  if (!ID.open) return;
  const R = ID.R, A = R.type_area, H_ = R.trim_mm.height, W_ = R.trim_mm.width;
  const pages = [0, W_];
  let svg = `<svg viewBox="-24 -14 ${2 * W_ + 48} ${H_ + 28}" preserveAspectRatio="xMidYMid meet">`;
  for (const [i, x0] of pages.entries()) {
    svg += `<rect x="${x0}" y="0" width="${W_}" height="${H_}" fill="#fff"/>`;
  }
  svg += `<rect x="0" y="0" width="${2 * W_}" height="${H_}" fill="none" stroke="#000" stroke-width=".35"/>`;
  if (ID.image) svg += `<image href="data:image/png;base64,${ID.image}" x="${W_}" y="0" width="${W_}" height="${H_}" preserveAspectRatio="none"/>`;
  else svg += `<text x="${W_ * 1.5}" y="${H_ / 2}" text-anchor="middle" font-size="6" fill="#999" font-family="system-ui">${ID.own || ID.previewing ? "Se desenează…" : "Mostra apare după OK (sau cu Preview)"}</text>`;
  // the running heads and folios of the parent page, as frames
  const head = R.running.head_from_trim_mm, folio = R.running.folio_from_trim_mm, size = R.running.size_pt * PTMM;
  // on the right-hand page the specimen draws its own
  const markers = [[A.outer_mm, "start"], ...(ID.image ? [] : [[2 * W_ - A.outer_mm, "end"]])];
  for (const [x, anchor] of markers) {
    svg += `<text x="${x}" y="${head + size}" text-anchor="${anchor}" font-size="${size * 1.1}" fill="#444" font-family="system-ui" letter-spacing=".4">&lt;NUMELE CAPITOLULUI&gt;</text>`;
    svg += `<text x="${x}" y="${H_ - folio}" text-anchor="${anchor}" font-size="${size * 1.1}" fill="#444" font-family="system-ui">${anchor === "start" ? 2 : 3}</text>`;
  }
  if (ID.guides) {
    for (const [i, x0] of pages.entries()) {
      const left = i === 0 ? A.outer_mm : A.inner_mm, right = i === 0 ? A.inner_mm : A.outer_mm;
      svg += `<rect x="${x0 + left}" y="${A.top_mm}" width="${W_ - left - right}" height="${H_ - A.top_mm - A.bottom_mm}" fill="none" stroke="#ff00ff" stroke-width=".3"/>`;
      const n = R.columns.count, g = R.columns.gutter_mm, cw = (W_ - left - right - (n - 1) * g) / n;
      for (let k = 1; k < n; k++) {
        const a = x0 + left + k * cw + (k - 1) * g;
        for (const x of [a, a + g]) svg += `<line x1="${x}" y1="${A.top_mm}" x2="${x}" y2="${H_ - A.bottom_mm}" stroke="#9933ff" stroke-width=".3"/>`;
      }
    }
  }
  if (ID.grid) {
    const step = stepMm();
    for (let y = A.top_mm; y <= H_ - A.bottom_mm + 0.01; y += step)
      svg += `<line x1="0" y1="${y}" x2="${2 * W_}" y2="${y}" stroke="#7fbfff" stroke-width=".18"/>`;
  }
  svg += `<line x1="${W_}" y1="0" x2="${W_}" y2="${H_}" stroke="#bbb" stroke-width=".3" stroke-dasharray="1.5 1.5"/></svg>`;
  $("id_board").innerHTML = svg;
}

async function specimen(draft) {
  if (!draft && !ID.own) { ID.image = ""; drawDocument(); return; }
  const ticket = (specimen.ticket = (specimen.ticket || 0) + 1);
  $("id_preview_note").textContent = draft ? "Preview…" : "";
  try {
    const {image, overflow} = await call(`${LAB.root}specimen/${state.look}/`, {method: "POST", ...(draft ? {body: JSON.stringify(payload(draft))} : {})});
    if (ticket !== specimen.ticket) return;
    ID.image = image;
    $("id_preview_note").textContent = (draft ? "Preview · " : "") + (overflow.length ? `nu încape: ${overflow.join(", ")}` : "");
  } catch (e) {
    if (ticket !== specimen.ticket) return;
    $("id_preview_note").textContent = "";
    toast(e.message, true);
  }
  drawDocument();
}

// --- preflight: what the layouts do against the rules ------------------------------------------------------------------
function countErrors(audit) {
  return Object.values(audit || {}).reduce((n, v) => n + (Array.isArray(v) ? v.length : countErrors(v)), 0);
}
function showPreflight() {
  const n = countErrors(ID.audit), b = $("id_pf");
  b.classList.toggle("bad", n > 0);
  b.querySelector("span").textContent = ID.audit == null ? "Preflight…" : n ? `${n} error${n === 1 ? "" : "s"}` : "No errors";
}
async function runPreflight(audit) {
  if (audit) { ID.audit = audit; showPreflight(); return; }
  ID.audit = null;
  showPreflight();
  if (!ID.own) { ID.audit = {}; showPreflight(); return; }
  try { ID.audit = (await call(`${LAB.root}audit/${state.look}/`)).audit; } catch (e) { toast(e.message, true); ID.audit = {}; }
  showPreflight();
}
function preflightTree(audit) {
  const rows = Object.entries(audit || {});
  if (!rows.length) return `<div class="id-pfrow">Nicio machetă de verificat.</div>`;
  return rows.map(([name, found]) => Array.isArray(found)
    ? `<details class="id-pfrow" ${found.length ? "open" : ""}><summary>${found.length ? "⚠" : "✓"} ${esc(name)} <small>${found.length || ""}</small></summary>${found.map(f =>
        `<div class="id-pfitem"><b>${esc(f.element)}</b> ${esc(f.what)}</div>`).join("")}</details>`
    : `<details class="id-pfrow" open><summary>${esc(name)} <small>${countErrors(found) || ""}</small></summary>${preflightTree(found)}</details>`).join("");
}
function preflight() {
  dialog({title: "Preflight", wide: true, pages: [["", () => `
      <div class="id-row"><label>Profile:</label><select disabled><option>[Reguli generale + ${esc(collection().name)}]</option></select></div>
      <div class="id-group"><h5>Error</h5><div class="id-pftree">${preflightTree(ID.audit)}</div></div>
      <p class="id-note">Machetele colecției, una câte una, față de oglinda paginii, coloane, accent, fețe și alinierea pozelor sus.</p>`]],
    buttons: "close"});
}

// --- the panels ------------------------------------------------------------------------------------------------------
function panelTab(tab) {
  ID.tab = tab;
  document.querySelectorAll(".id-ptabs [data-tab]").forEach(t => t.classList.toggle("on", t.dataset.tab === tab));
  const rows = tab === "para"
    ? [["[Basic Paragraph]", "", true], ...PARA.map(r => [roleName(r), r]),
       ["Libere (în machetă)", "group"], ...(ID.T.free || []).map(f => [f, "free"])]
    : [["[None]", "", true], [roleName("drop_cap"), "drop_cap"]];
  if (tab === "char" && ID.sel !== "drop_cap") ID.sel = "drop_cap";
  if (tab === "para" && ID.sel === "drop_cap") ID.sel = "text_serif";
  $("id_styles").innerHTML = rows.map(([name, role, base]) => role === "group"
      ? `<div class="id-srow group"><span class="id-tri">▾</span><span class="id-folder">▭</span>${esc(name)}</div>`
      : `<div class="id-srow ${role === "free" ? "free" : ""} ${role && role === ID.sel ? "on" : ""} ${base ? "base" : ""}" data-role="${role}">${role === "free" ? "<span class='id-indent'></span>" : ""}${esc(name)}${
          role && role !== "free" ? `<small>${esc(summaryFont(role))}</small>` : ""}</div>`).join("");
  $("id_cur").textContent = ID.sel && ID.sel !== "free" ? roleName(ID.sel) : "";
  $("id_styles").querySelectorAll(".id-srow[data-role]").forEach(row => {
    const role = row.dataset.role;
    row.onclick = () => { if (role && role !== "free") { ID.sel = role; panelTab(tab); } };
    row.ondblclick = () => {
      if (role === "free") toast("Citatul și insigna sunt libere: fiecare machetă le dă stilul ei.", true);
      else if (role === "drop_cap") characterStyleOptions();
      else if (role) paragraphStyleOptions(role);
      else toast("Stilul de bază nu are corespondent la noi: fiecare text are un rol.", true);
    };
  });
}
function summaryFont(role) {
  const s = ID.T[role];
  const size = role === "crosshead" ? fixed(s.scale * ID.T.text_serif.size_pt?.[1], 1) : role === "drop_cap" ? "" : s.size_pt ? fixed(s.size_pt[1], 1) : "";
  return [fontName(s.font), size && `${size} pt`].filter(Boolean).join(" · ");
}

const SWATCHES = [["[None]", null, "none"], ["[Registration]", null, "#000"], ["[Paper]", "paper", "#fff"], ["[Black]", "ink", "#000"]];
function swatches() {
  const accent = ID.T.accent;
  $("id_swlist").innerHTML = [...SWATCHES.map(([n, , c]) => `<div class="id-swrow"><i style="background:${c === "none" ? "linear-gradient(to top right,#fff 45%,#e00 45%,#e00 55%,#fff 55%)" : c}"></i>${n}<span class="grow"></span><small>${n === "[Black]" || n === "[Registration]" ? "✎̸" : ""}</small></div>`),
    `<div class="id-swrow" id="id_accent" title="Dublu clic: Swatch Options"><i style="background:${accent}"></i>Accent<span class="grow"></span><small>${accent}</small><b class="id-cmyk">▣</b></div>`].join("");
  $("id_accent").ondblclick = swatchOptions;
}

// --- dialogs -----------------------------------------------------------------------------------------------------------
// {title, head?: () => html, pages: [[name, render(), enabled?]], ok?(), cancel?(), preview?(draft), buttons?, reset?()}
function dialog(spec) {
  const m = $("id_modal");
  const live = spec.pages.filter(([name, render]) => render);
  let page = spec.start && live.some(([n]) => n === spec.start) ? spec.start : live[0][0];
  const d = {
    spec,
    close() { m.hidden = true; m.innerHTML = ""; ID.dialog = null; ID.previewing = false; },
    cancel() { d.close(); spec.cancel?.(); },
    async ok() {
      const button = m.querySelector(".id-ok");
      if (button) button.disabled = true;
      try { if (spec.ok && (await spec.ok()) === false) { if (button) button.disabled = false; return; } d.close(); }
      catch (e) { toast(e.message, true); if (button) button.disabled = false; }
    },
    render() {
      const listed = spec.pages.length > 1;
      m.innerHTML = `<div class="id-dlg ${spec.wide ? "wide" : ""} ${listed ? "" : "single"}"><div class="id-dtitle">${esc(spec.title)}</div>
        <div class="id-dmain">${listed ? `<ul class="id-cats">${spec.pages.map(([name, render]) =>
            `<li class="${name === page ? "on" : ""} ${render ? "" : "off"}" data-page="${esc(name)}">${esc(name)}</li>`).join("")}</ul>` : ""}
          <div class="id-dpage">${spec.head ? `<div class="id-dhead">${spec.head()}</div>` : ""}${listed ? `<h4>${esc(page)}</h4>` : ""}
            <div class="id-dcontent">${(spec.pages.find(([n]) => n === page)[1] || (() => `<p class="id-note">Nu se folosește în revistă.</p>`))()}</div></div></div>
        <div class="id-dfoot">${spec.preview ? `<label class="id-check"><input type="checkbox" id="id_pv" ${ID.previewing ? "checked" : ""}> Preview</label>` : ""}<span class="grow"></span>
          ${spec.buttons === "close" ? `<button class="id-btn id-ok">OK</button>` : `<button class="id-btn quiet id-cancel">Cancel</button><button class="id-btn id-ok">OK</button>`}</div></div>`;
      m.querySelectorAll(".id-cats li").forEach(li => { li.onclick = () => { page = li.dataset.page; d.render(); }; });
      m.querySelector(".id-cancel")?.addEventListener("click", d.cancel);
      m.querySelector(".id-ok").addEventListener("click", d.ok);
      const pv = $("id_pv");
      if (pv) pv.onchange = () => { ID.previewing = pv.checked; spec.preview(pv.checked); };
      m.querySelectorAll("[data-k]").forEach(el => {
        el.addEventListener("change", () => {
          try { spec.set(el.dataset.k, el); } catch (e) { toast(e.message, true); }
          d.render();
          if (ID.previewing && spec.preview) spec.preview(true);
        });
      });
      spec.wire?.(m, d);
    },
  };
  ID.dialog = d;
  m.hidden = false;
  d.render();
  return d;
}

// little builders for the dialog pages
const row = (label, control, extra = "") => `<div class="id-row ${extra}"><label>${label}</label>${control}</div>`;
const pair = (l1, c1, l2, c2) => `<div class="id-pair">${row(l1, c1)}${row(l2, c2)}</div>`;
const num = (k, value, opts = {}) => `<span class="id-num ${opts.disabled ? "dis" : ""}"><span class="id-spin">⬍</span><input type="text" ${opts.disabled ? "disabled" : `data-k="${k}"`} value="${esc(value)}" ${opts.title ? `title="${esc(opts.title)}"` : ""}></span>`;
const sel = (k, options, value, disabled) => `<select ${disabled ? "disabled" : `data-k="${k}"`}>${options.map(o => {
  const [v, t] = Array.isArray(o) ? o : [o, o];
  return `<option value="${esc(v)}" ${String(v) === String(value ?? "") ? "selected" : ""}>${esc(t)}</option>`;
}).join("")}</select>`;
const box = (k, label, checked, disabled) => `<label class="id-check ${disabled ? "dis" : ""}"><input type="checkbox" ${disabled ? "disabled" : `data-k="${k}"`} ${checked ? "checked" : ""}> ${label}</label>`;
const group = (title, html) => `<div class="id-group">${title ? `<h5>${title}</h5>` : ""}${html}</div>`;
const IMPOSED = "Impus de Reguli generale";
const imposed = value => num("", value, {disabled: true, title: IMPOSED});
const note = text => `<p class="id-note">${text}</p>`;
const unused = () => note("Nu se folosește în revistă.");

// --- the Paragraph Style Options of a role --------------------------------------------------------------------------------
const PARA_PAGES = ["General", "Basic Character Formats", "Advanced Character Formats", "Indents and Spacing", "Tabs", "Paragraph Rules",
  "Paragraph Border", "Paragraph Shading", "Keep Options", "Hyphenation", "Justification", "Span Columns", "Drop Caps and Nested Styles",
  "GREP Style", "Bullets and Numbering", "Character Color", "OpenType Features", "Underline Options", "Strikethrough Options", "Export Tagging"];
const CHAR_PAGES = ["General", "Basic Character Formats", "Advanced Character Formats", "Character Color", "OpenType Features",
  "Underline Options", "Strikethrough Options", "Export Tagging"];

function fontControls(k, file) {
  const families = fontsByFamily(), family = familyOf(file);
  const styles = families[family] || [];
  return pair("Font Family:", `<select data-k="${k}.family" class="id-wide"><option value=""></option>${Object.keys(families).map(f =>
      `<option value="${f}" ${f === family ? "selected" : ""}>${esc(spaced(f))}</option>`).join("")}</select>`,
    "Font Style:", `<select data-k="${k}.style" ${family ? "" : "disabled"}>${styles.map(s =>
      `<option value="${s.file}" ${s.file === file ? "selected" : ""}>${esc(spaced(s.style))}</option>`).join("")}</select>`);
}
function setFont(spec, key, el) {
  if (key === "family") {
    const styles = fontsByFamily()[el.value] || [];
    spec.font = el.value ? (styles.find(s => s.style === "Regular") || styles[0]).file : null;
  } else spec.font = el.value || null;
}

function sizeOf(draft, role) {
  return role === "crosshead" ? draft.crosshead.scale * (draft.text_serif.size_pt?.[1] || 9) : draft[role].size_pt?.[1];
}

function settingsText(draft, role) {
  const s = draft[role], parts = [role === "crosshead" ? roleName("text_serif") : "[No Paragraph Style]"];
  if (s.font) parts.push(`Font: ${fontName(s.font)}`);
  const size = sizeOf(draft, role);
  if (size) parts.push(`size: ${fixed(size, 2)} pt`);
  if (role !== "crosshead" && s.size_pt && s.size_pt[0] !== s.size_pt[1]) parts.push(`smallest when fitting: ${fixed(s.size_pt[0], 2)} pt`);
  if (role === "crosshead" || role === "text_serif") parts.push(`leading: ${fixed(stepMm(draft) / PTMM, 2)} pt`);
  else if (s.leading && size) parts.push(`leading: ${fixed(s.leading * size, 2)} pt`);
  if (s.tracking) parts.push(`tracking: ${fixed(s.tracking * 1000, 0)}`);
  if (s.uppercase === true) parts.push("All Caps");
  if (s.color) parts.push(`color: ${s.color}`);
  if (GRIDDED.has(role)) parts.push("align to baseline grid");
  if (role === "text_serif") parts.push(`drop cap lines: ${ID.R.drop_cap.lines}`, `paragraph: ${draft.paragraph === "indent" ? "first line indent" : "space between"}`);
  if (role === "crosshead") parts.push(`space before: ${ID.R.crosshead.lines_above} line`);
  if (s.styles?.length) parts.push(`design styles: ${s.styles.join(", ")}`);
  if (s.faces?.length) parts.push(`alternate faces: ${s.faces.join(", ")}`);
  return parts.join(" + ");
}

function parseNumber(text, what) {
  const v = Number(String(text).replace(",", ".").replace(/[^\d.\-]/g, ""));
  if (String(text).trim() === "") return null;
  if (Number.isNaN(v)) throw new Error(`${what}: nu e un număr`);
  return v;
}

function paragraphStyleOptions(role) {
  const draft = clone(ID.T), before = clone(ID.T);
  const s = () => draft[role];
  const cross = role === "crosshead", body = role === "text_serif";
  const pages = {
    "General": () => {
      const faces = state.data.fonts;
      return pair("Based On:", sel("", [[cross ? "ts" : "", cross ? roleName("text_serif") : "[No Paragraph Style]"]], cross ? "ts" : "", true),
                  "Next Style:", sel("", [[NEXT[role] || "same", NEXT[role] ? roleName(NEXT[role]) : "[Same style]"]], NEXT[role] || "same", true)) +
        row("Shortcut:", `<input type="text" disabled>`) +
        group("Style Settings:", `<div class="id-settings">${esc(settingsText(draft, role))}</div><div class="id-right"><button class="id-btn quiet small" id="id_reset">Reset To Base</button></div>`) +
        (cross ? "" : group("Alternate faces (o machetă le poate alege):", `<select multiple size="5" data-k="faces" class="id-multi">${faces.map(f =>
          `<option value="${f}" ${(s().faces || []).includes(f) ? "selected" : ""}>${esc(fontName(f))}</option>`).join("")}</select>`)) +
        box("", "Apply Style to Selection", false, true);
    },
    "Basic Character Formats": () => {
      const size = sizeOf(draft, role), sp = s();
      const leading = GRIDDED.has(role) ? fixed(stepMm(draft) / PTMM, 2) : sp.leading && size ? fixed(sp.leading * size, 2) : sp.leading ? `${fixed(sp.leading * 100, 1)}%` : "";
      return fontControls("font", sp.font) +
        pair("Size:", num("size", size ? `${fixed(size, 2)} pt` : ""),
             "Leading:", cross ? imposed(`${leading} pt`) : num("leading", leading && !String(leading).endsWith("%") ? `${leading} pt` : leading,
               {title: body ? "Grila de rânduri: interlinia × corpul" : ""})) +
        pair("Kerning:", sel("", ["Metrics"], "Metrics", true), "Tracking:", cross ? imposed("0") : num("tracking", sp.tracking == null ? "" : fixed(sp.tracking * 1000, 0))) +
        pair("Case:", sel("case", [["", ""], ["false", "Normal"], ["true", "All Caps"]], sp.uppercase == null ? "" : String(sp.uppercase)),
             "Position:", sel("", ["Normal"], "Normal", true)) +
        (cross ? "" : pair("Smallest size:", body ? imposed(`${fixed(size - ID.R.fitting.shrink_pt, 2)} pt`) : num("min", sp.size_pt ? `${fixed(sp.size_pt[0], 2)} pt` : ""), "", "")) +
        `<div class="id-checks">${box("", "Underline", false, true)}${box("", "Ligatures", true, true)}${box("", "No Break", false, true)}${box("", "Strikethrough", false, true)}</div>` +
        note(body ? `Un singur corp: grila de rânduri îl urmează (${fixed(stepMm(draft) / PTMM, 2)} pt). La încadrare scade cel mult ${ID.R.fitting.shrink_pt} pt, interlinia rămâne.`
          : cross ? "Interlinia: cea a grilei. Corpul se ține ca multiplu al textului serif." : "Smallest size: cât poate scădea la încadrare. Un câmp gol: cum îl are designul.");
    },
    "Advanced Character Formats": () => pair("Horizontal Scale:", num("", "100%", {disabled: true}), "Vertical Scale:", num("", "100%", {disabled: true})) +
      pair("Baseline Shift:", num("", "0 pt", {disabled: true}), "Skew (False Italic):", num("", "0°", {disabled: true})) +
      row("Language:", sel("", ["[Limba revistei]"], "", true)),
    "Indents and Spacing": () => row("Alignment:", sel("", ["[În machetă]"], "", true)) + box("", "Balance Ragged Lines", false, true) +
      pair("Left Indent:", num("", "0 mm", {disabled: true}), "Right Indent:", num("", "0 mm", {disabled: true})) +
      pair("First Line Indent:", body ? sel("paragraph", [["indent", "Retras"], ["space", "0 mm"]], draft.paragraph) : num("", "", {disabled: true}),
           "Last Line Indent:", num("", "0 mm", {disabled: true})) +
      pair("Space Before:", cross ? imposed(`${ID.R.crosshead.lines_above} rând`) : num("", "", {disabled: true}),
           "Space After:", body ? num("", draft.paragraph === "space" ? "1 rând" : "0 mm", {disabled: true}) : num("", "", {disabled: true})) +
      row("Align to Grid:", sel("", [GRIDDED.has(role) ? "All Lines" : "None"], "", true)) +
      note(GRIDDED.has(role) ? "Pe grila de rânduri, întotdeauna (Reguli generale)." : "Liber de grila de rânduri."),
    "Keep Options": () => row("Keep with Previous", box("", "", false, true)) + pair("Keep with Next:", num("", cross ? "" : "", {disabled: true}), "", "") +
      box("", "Keep Lines Together", false, true) + row("Start Paragraph:", sel("", ["Anywhere"], "", true)) +
      note("Văduvele și orfanele: le rescrie writerul (încă de făcut)."),
    "Hyphenation": () => box("", "Hyphenate", false, true) + note("Despărțirea în silabe: opțională, încă nefăcută."),
    "Justification": () => note(`Aliniat stânga-dreapta doar pe ${ID.R.justify.min_columns} coloane sau mai multe (Reguli generale); alinierea o alege macheta.`),
    "Span Columns": () => row("Paragraph Layout:", sel("", ["[În machetă]"], "", true)) + note(`Textul ocupă 1, 2 sau ${ID.R.columns.count} coloane, după machetă.`),
    "Drop Caps and Nested Styles": () => body
      ? group("Drop Caps", pair("Lines:", imposed(ID.R.drop_cap.lines), "Characters:", imposed("1")) +
          row("Character Style:", sel("", [roleName("drop_cap")], "", true)) + box("", "Align Left Edge", false, true) + box("", "Scale for Descenders", false, true)) +
        group("Nested Styles", `<div class="id-empty">No Nested Styles</div>`) + note("O letrină pe pagină sau pe dublă pagină. Fontul ei: stilul de caracter Letrină.")
      : group("Drop Caps", pair("Lines:", num("", "0", {disabled: true}), "Characters:", num("", "0", {disabled: true}))) + note("Letrina stă doar în textul serif."),
    "Character Color": () => {
      const allowed = ID.R.accent.roles.includes(role);
      const value = cross ? null : s().color ?? null;
      const list = [["", "[Din design]", "transparent"], ["paper", "[Paper]", "#fff"], ["ink", "[Black]", "#000"], ["muted", "Gri", "#8a8a8a"], ["accent", "Accent", draft.accent]];
      return `<div class="id-swpick">${list.map(([v, n, c]) => `<label class="${v === "accent" && !allowed ? "dis" : ""}"><input type="radio" name="id_color" ${cross || (v === "accent" && !allowed) ? "disabled" : `data-k="color"`} value="${v}" ${String(value ?? "") === v ? "checked" : ""}><i style="background:${c}"></i>${n}</label>`).join("")}</div>` +
        note(allowed ? "Accentul e permis la acest rol." : `Accentul doar la ${ID.R.accent.roles.map(roleName).join(", ")} (Reguli generale).`);
    },
  };
  const spec = {
    title: "Paragraph Style Options",
    wide: true,
    preview: on => { if (on) specimen(draft); else { specimen(); } },
    head: () => row("Style Name:", `<input type="text" value="${esc(roleName(role))}" disabled class="id-wide">`) + row("Location:", `<span class="id-loc">${esc(collection().name)}</span>`),
    pages: PARA_PAGES.map(name => [name, pages[name]]),
    set(k, el) {
      const sp = s(), v = el.value;
      if (k === "font.family" || k === "font.style") return setFont(sp, k.split(".")[1], el);
      if (k === "faces") { sp.faces = [...el.selectedOptions].map(o => o.value); return; }
      if (k === "case") { sp.uppercase = v === "" ? null : v === "true"; return; }
      if (k === "paragraph") { draft.paragraph = v; return; }
      if (k === "color") { sp.color = v || null; return; }
      if (k === "tracking") { const t = parseNumber(v, "Tracking"); sp.tracking = t == null ? null : t / 1000; return; }
      if (k === "size") {
        const size = parseNumber(v, "Size");
        if (cross) { if (!size) throw new Error("Intertitlul are nevoie de un corp."); draft.crosshead.scale = +(size / (draft.text_serif.size_pt?.[1] || 9)).toFixed(4); return; }
        if (size == null) { sp.size_pt = null; return; }
        const old = sp.size_pt?.[1];
        if (sp.leading && old && !body) sp.leading = +(sp.leading * old / size).toFixed(4);   // the leading in points is kept (the grid follows the body)
        sp.size_pt = body ? [size, size] : [Math.min(sp.size_pt?.[0] ?? size, size), size];
        return;
      }
      if (k === "min") {
        const min = parseNumber(v, "Smallest size");
        if (min == null) return;
        if (!sp.size_pt) throw new Error("Dă întâi corpul (Size).");
        if (min > sp.size_pt[1]) throw new Error("Cel mai mic corp nu poate trece de Size.");
        sp.size_pt = [min, sp.size_pt[1]];
        return;
      }
      if (k === "leading") {
        if (String(v).trim() === "") { sp.leading = null; return; }
        if (String(v).includes("%")) { sp.leading = parseNumber(v, "Leading") / 100; return; }
        const size = sizeOf(draft, role);
        if (!size) throw new Error("Dă întâi corpul (Size), sau interlinia în % (ex. 120%).");
        sp.leading = +(parseNumber(v, "Leading") / size).toFixed(4);
      }
    },
    wire(m, d) {
      const reset = m.querySelector("#id_reset");
      if (reset) reset.onclick = () => {
        if (cross) draft.crosshead = clone(before.crosshead); else draft[role] = clone(before[role]);
        if (body) draft.paragraph = before.paragraph;
        d.render();
      };
    },
    cancel: () => { if (ID.previewing) { ID.previewing = false; specimen(); } },
    ok: () => saveTypography(draft),
  };
  dialog(spec);
}

function characterStyleOptions() {
  const draft = clone(ID.T);
  const pages = {
    "General": () => pair("Based On:", sel("", ["[None]"], "", true), "Shortcut:", `<input type="text" disabled>`) +
      group("Style Settings:", `<div class="id-settings">[None] + Font: ${esc(fontName(draft.drop_cap.font))} + ${ID.R.drop_cap.lines} lines</div>`),
    "Basic Character Formats": () => fontControls("font", draft.drop_cap.font) +
      pair("Size:", imposed(`${ID.R.drop_cap.lines} rânduri`), "Leading:", num("", "", {disabled: true})) +
      pair("Kerning:", sel("", ["Metrics"], "", true), "Tracking:", num("", "", {disabled: true})) +
      note("Mărimea letrinei: cât trei rânduri ale textului serif (Reguli generale)."),
    "Advanced Character Formats": () => pair("Horizontal Scale:", num("", "100%", {disabled: true}), "Vertical Scale:", num("", "100%", {disabled: true})),
    "Character Color": () => note("Letrina poate lua accentul colecției; o alege macheta."),
  };
  dialog({
    title: "Character Style Options", wide: true,
    preview: on => { if (on) specimen(draft); else specimen(); },
    head: () => row("Style Name:", `<input type="text" value="${esc(roleName("drop_cap"))}" disabled class="id-wide">`) + row("Location:", `<span class="id-loc">${esc(collection().name)}</span>`),
    pages: CHAR_PAGES.map(name => [name, pages[name]]),
    set(k, el) {
      setFont(draft.drop_cap, k.split(".")[1], el);
      if (!draft.drop_cap.font) throw new Error("Letrina are nevoie de un font.");
    },
    cancel: () => { if (ID.previewing) { ID.previewing = false; specimen(); } },
    ok: () => saveTypography(draft),
  });
}

function swatchOptions() {
  const draft = clone(ID.T);
  const rgb = () => [1, 3, 5].map(i => parseInt(draft.accent.slice(i, i + 2), 16));
  dialog({
    title: "Swatch Options",
    pages: [["", () => {
      const [r, g, b] = rgb();
      return row("Swatch Name:", `<input type="text" value="Accent" disabled class="id-wide">`) + box("", "Name with Color Value", false, true) +
        row("Color Type:", sel("", ["Process"], "", true)) + row("Color Mode:", sel("", ["RGB"], "", true)) +
        `<div class="id-swatchbig" style="background:${draft.accent}"></div>` +
        [["R", r, "#f33"], ["G", g, "#3c3"], ["B", b, "#39f"]].map(([n, v, c], i) =>
          `<div class="id-slider"><b>${n}</b><input type="range" min="0" max="255" value="${v}" data-k="rgb${i}" style="accent-color:${c}">${num(`rgb${i}`, v)}</div>`).join("") +
        row("#", num("hex", draft.accent.slice(1).toUpperCase())) +
        note(`Accentul colecției: doar pe ${ID.R.accent.roles.map(roleName).join(", ")} (Reguli generale).`);
    }]],
    preview: on => { if (on) specimen(draft); else specimen(); },
    set(k, el) {
      if (k === "hex") {
        const v = el.value.trim().replace(/^#/, "");
        if (!/^[0-9a-f]{6}$/i.test(v)) throw new Error("Culoarea: 6 cifre hexa, ex. C75990");
        draft.accent = `#${v.toUpperCase()}`;
        return;
      }
      const parts = rgb(), i = Number(k.slice(3));
      parts[i] = Math.max(0, Math.min(255, Math.round(parseNumber(el.value, "Culoarea") || 0)));
      draft.accent = "#" + parts.map(p => p.toString(16).padStart(2, "0")).join("").toUpperCase();
    },
    cancel: () => { if (ID.previewing) { ID.previewing = false; specimen(); } },
    ok: () => saveTypography(draft),
  });
}

function payload(draft) {
  const next = clone(draft);
  const s = next.text_serif.size_pt;
  if (s) next.text_serif.size_pt = [s[1], s[1]];
  for (const role of ["text_light", "title_serif", "title_light", "subtitle", "caption"]) {
    const p = next[role].size_pt;
    if (p && (p[0] == null || p[1] == null)) next[role].size_pt = null;
  }
  return next;
}

async function saveTypography(draft) {
  const c = collection();
  const answer = await call(`${LAB.root}collection/${state.look}/`, {method: "POST", body: JSON.stringify(payload(draft))});
  ID.T = answer.typography;
  const wasOwn = ID.own;
  ID.own = true;
  ID.previewing = false;
  state.data = await call(LAB.designs);
  toast(wasOwn ? `Stilurile colecției ${c.name} sunt salvate.` : `${c.name} e acum pe reguli: coloane, grila de rânduri, capul de pagină.`, true);
  panelTab(ID.tab);
  swatches();
  runPreflight(answer.audit);
  specimen();
  draw();
}

// --- the general rules ---------------------------------------------------------------------------------------------------
async function saveRules(next) {
  const answer = await call(`${LAB.root}rules/`, {method: "POST", body: JSON.stringify(next)});
  state.data.rules = {rules: answer.rules, column_width: answer.column_width, area: answer.area, columns: answer.columns};
  ID.R = clone(answer.rules);
  const mine = answer.audit?.[state.look];
  if (mine) runPreflight(mine); else runPreflight();
  toast("Regulile generale sunt salvate: toate colecțiile pe reguli le urmează de acum.", true);
  drawDocument();
  if (ID.own) specimen();
  draw();
}

function rulesDialog(spec) {
  const draft = clone(ID.R), before = clone(ID.R);
  const get = path => path.split(".").reduce((v, k) => v?.[k], draft);
  const put = (path, value) => { const keys = path.split("."), last = keys.pop(); keys.reduce((v, k) => v[k], draft)[last] = value; };
  dialog({
    ...spec(draft, get),
    set(k, el) {
      if (k === "chain") { ID.chain = el.checked; return; }
      const v = parseNumber(el.value, "Valoarea");
      if (v == null) throw new Error("Câmpul nu poate rămâne gol.");
      if (ID.chain && k.startsWith("type_area.")) for (const side of ["top_mm", "bottom_mm", "inner_mm", "outer_mm"]) put(`type_area.${side}`, v);
      else put(k, v);
      if (ID.previewing) { ID.R = draft; drawDocument(); }
    },
    preview: spec(draft, get).preview ? on => { ID.R = on ? draft : before; drawDocument(); } : null,
    cancel: () => { ID.R = before; ID.previewing = false; drawDocument(); },
    ok: async () => {
      if (JSON.stringify(draft) === JSON.stringify(before)) { ID.R = before; return; }
      try { await saveRules(draft); } catch (e) { ID.R = before; drawDocument(); throw e; }
    },
  });
}
const mmField = (k, get) => num(k, `${fixed(get(k), 3)} mm`);
const ptField = (k, get) => num(k, `${fixed(get(k), 2)} pt`);

function documentSetup() {
  const R = ID.R;
  dialog({
    title: "Document Setup",
    pages: [["", () => row("Intent:", sel("", ["Print"], "", true)) +
      pair("Number of Pages:", num("", "", {disabled: true}), "Start Page #:", num("", "1", {disabled: true})) + box("", "Facing Pages", true, true) + box("", "Primary Text Frame", false, true) +
      group("", row("Page Size:", sel("", ["A4"], "", true)) +
        pair("Width:", num("", `${R.trim_mm.width} mm`, {disabled: true}), "Orientation:", `<span class="id-orient">▯ ▭</span>`) +
        pair("Height:", num("", `${R.trim_mm.height} mm`, {disabled: true}), "Binding:", `<span class="id-orient">⟦ ⟧</span>`)) +
      group("Bleed and Slug", `<table class="id-bleed"><tr><th></th><th>Top</th><th>Bottom</th><th>Inside</th><th>Outside</th></tr>
        <tr><td>Bleed:</td>${"<td>3 mm</td>".repeat(4)}</tr><tr><td>Slug:</td>${"<td>0 mm</td>".repeat(4)}</tr></table>`) +
      note("Formatul și marginea de tăiere le dă tipografia; nu se schimbă de aici.")]],
    buttons: "close",
  });
}

function marginsAndColumns() {
  rulesDialog((draft, get) => ({
    title: "Margins and Columns",
    preview: true,
    pages: [["", () => group("Margins", `<div class="id-margins">${pair("Top:", mmField("type_area.top_mm", get), "Inside:", mmField("type_area.inner_mm", get))}
          ${pair("Bottom:", mmField("type_area.bottom_mm", get), "Outside:", mmField("type_area.outer_mm", get))}
          <label class="id-chain" title="Make all settings the same"><input type="checkbox" data-k="chain" ${ID.chain ? "checked" : ""}>⛓</label></div>`) +
      group("Columns", pair("Number:", num("columns.count", get("columns.count")), "Gutter:", mmField("columns.gutter_mm", get)) +
        row("Column Direction:", sel("", ["Horizontal"], "", true))) +
      box("", "Adjust Layout", true, true) +
      note(`Lățimea unei coloane: ${fixed((draft.trim_mm.width - draft.type_area.inner_mm - draft.type_area.outer_mm - (draft.columns.count - 1) * draft.columns.gutter_mm) / draft.columns.count, 3)} mm. Textul nu iese din oglindă; pozele merg pe coloane sau ies la margine. Coperta și cuprinsul își păstrează regulile lor.`)]],
  }));
}

function numbering() {
  rulesDialog((draft, get) => ({
    title: "Numbering & Section Options",
    pages: [["", () => box("", "Start Section", true, true) + row("Automatic Page Numbering", box("", "", true, true)) +
      group("Page Numbering", row("Style:", sel("", ["1, 2, 3, 4..."], "", true)) + row("Section Marker:", `<input type="text" disabled value="[numele capitolului]" class="id-wide">`)) +
      group("Pe A-Parent: capul de pagină și numărul", pair("Size:", ptField("running.size_pt", get), "Font:", sel("", ["[fontul logo-ului]"], "", true)) +
        pair("Head from top:", mmField("running.head_from_trim_mm", get), "Folio from bottom:", mmField("running.folio_from_trim_mm", get)) +
        row("Color:", sel("", ["[alb sau negru, după poză]"], "", true))) +
      note("Pe toate paginile, și peste poze. Doar numele capitolului.")]],
  }));
}

const PREF_PAGES = ["General", "Interface", "UI Scaling", "Type", "Advanced Type", "Composition", "Units & Increments", "Grids",
  "Guides & Pasteboard", "Dictionary", "Spelling", "Autocorrect", "Notes", "Track Changes", "Story Editor Display", "Display Performance",
  "GPU Performance", "Appearance of Black", "File Handling", "Clipboard Handling", "Technology Previews"];
function preferences(start) {
  rulesDialog((draft, get) => ({
    title: "Preferences",
    wide: true,
    start,
    pages: PREF_PAGES.map(name => [name, {
      "General": () => row("Page Numbering View:", sel("", ["Section Numbering"], "", true)) + note("Regulile de aici sunt pentru toate colecțiile."),
      "Composition": () => group("Text Frame Fitting", pair("Shrink up to:", ptField("fitting.shrink_pt", get), "Leading:", sel("", ["Fixed"], "", true)) +
            row("Then:", sel("", ["Writer shortens"], "", true))) +
        group("Justification", pair("Justify from:", num("justify.min_columns", get("justify.min_columns")), "", "") + note("Aliniat stânga-dreapta doar de la atâtea coloane.")) +
        group("Titles", pair("Leading min:", num("titles.leading.0", get("titles.leading.0")), "Leading max:", num("titles.leading.1", get("titles.leading.1"))) + note("× corpul.")) +
        group("Crossheads and Drop Caps", pair("Free lines above crosshead:", num("crosshead.lines_above", get("crosshead.lines_above")), "Drop cap lines:", num("drop_cap.lines", get("drop_cap.lines")))) +
        group("Accent", `<div class="id-settings">${ID.R.accent.roles.map(roleName).join(", ")}</div>`),
      "Units & Increments": () => group("Ruler Units", pair("Horizontal:", sel("", ["Millimeters"], "", true), "Vertical:", sel("", ["Millimeters"], "", true))) +
        group("Other Units", pair("Text Size:", sel("", ["Points"], "", true), "Stroke:", sel("", ["Points"], "", true))),
      "Grids": () => group("Baseline Grid", pair("Color:", sel("", ["Light Blue"], "", true), "Relative To:", sel("", ["Top Margin"], "", true)) +
          pair("Start:", num("", `${fixed(get("type_area.top_mm"), 2)} mm`, {disabled: true}), "Increment Every:", num("", `${fixed(stepMm() / PTMM, 2)} pt`, {disabled: true, title: "Din textul serif al colecției"})) +
          pair("Leading min:", num("baseline.leading.0", get("baseline.leading.0")), "Leading max:", num("baseline.leading.1", get("baseline.leading.1"))) +
          note("Pasul grilei vine din textul serif al fiecărei colecții (corp × interlinie); aici, cât poate fi interlinia. Pe grilă: textul serif și intertitlurile.")) +
        group("Document Grid", pair("Gridline Every:", num("", "", {disabled: true}), "Subdivisions:", num("", "", {disabled: true}))),
      "Guides & Pasteboard": () => group("Color", pair("Margins:", sel("", ["Magenta"], "", true), "Columns:", sel("", ["Violet"], "", true))) +
        group("Guide Options", pair("Snap to Zone:", mmField("photos.top_to_type_area_within_mm", get), "Tolerance:", mmField("photos.tolerance_mm", get)) +
          note("O poză al cărei vârf ajunge la atâția mm de oglindă se lipește de oglinda de sus.")),
    }[name] || null]),
  }));
}

// --- entry points: the two buttons of the lab --------------------------------------------------------------------------
$("general").onclick = () => openWorkspace(() => marginsAndColumns());
$("collection").onclick = () => openWorkspace(() => panelTab("para"));
})();
