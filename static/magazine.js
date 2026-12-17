import { post, upload } from "./api.js";
import { Flip } from "./flip.js";
import { Picker } from "./picker.js";

const $ = id => document.getElementById(id);

// --- more photographs
$("language")?.addEventListener("change", e => e.currentTarget.submit());

const adding = $("adding");
if (adding) {
  const room = Math.max(adding.dataset.limit - adding.dataset.admitted, 0);
  const picker = new Picker(adding.querySelector("[data-picker]"), room, 25, `There is room for ${room} more.`);
  $("add").addEventListener("click", () => adding.showModal());
  $("adding-close").addEventListener("click", () => adding.close());
  $("adding-go").addEventListener("click", async event => {
    const files = picker.chosen, error = $("adding-error");
    error.textContent = files.length ? "" : "Choose some photos first.";
    if (!files.length) return;
    event.target.disabled = true;
    const failed = await upload(adding.dataset.upload, files, (done, total) => { $("adding-status").textContent = `${done} of ${total} uploaded`; });
    event.target.disabled = false;
    if (failed.length === files.length) { error.textContent = failed.slice(0, 3).join(" "); return; }
    const reply = await post(adding.dataset.build);
    if (reply.ok) location.href = reply.data.job; else error.textContent = reply.error;
  });
}

const pages = $("pages");
if (pages) editing();

function editing() {
  const words = $("words"), field = words.elements.value, error = $("error"), room = $("room");
  const picture = $("picture"), frame = $("frame"), img = frame.querySelector("img"), zoom = $("zoom"), tray = $("tray");
  let open = null;                          // {kind, unit, slot, before, ...}
  let saving = Promise.resolve(true);
  const queue = task => (saving = saving.then(task, task));          // one change at a time, in order

  const find = o => document.querySelector(`#${CSS.escape(o.unit)} .spot.${o.kind}[data-slot="${o.slot}"]`);
  const mark = () => {
    document.querySelectorAll(".spot.active").forEach(s => s.classList.remove("active"));
    if (open) document.querySelectorAll(`#${CSS.escape(open.unit)} .spot.${open.kind}[data-slot="${open.slot}"]`).forEach(s => s.classList.add("active"));
  };
  const close = () => { open = null; words.hidden = picture.hidden = true; mark(); };
  const url = (o, name) => $(o.unit).dataset[name];
  const changed = () => open?.kind === "words" ? field.value !== open.before : open?.kind === "photo" && (open.moved || $("photo-words").value !== open.told);

  // --- leafing through. The pages that can be changed lie on the open magazine and step aside while a sheet turns.
  const stage = $("stage"), place_ = `at:${location.pathname}`;
  const sheets = () => [...pages.querySelectorAll(".sheet")], addresses = () => sheets().map(s => s.querySelector("img").src);
  let seen = -1;
  const flip = new Flip(stage, addresses(), (shown, first, last) => {
    sheets().forEach((sheet, i) => {
      sheet.classList.toggle("shown", shown.includes(i + 1));
      sheet.classList.toggle("right", !flip.wide || i % 2 === 0);
    });
    $("where").textContent = `${shown.length > 1 ? `Pages ${shown[0]} and ${shown[1]}` : `Page ${shown[0]}`} of ${flip.pages.length}`;
    document.querySelector("[data-turn='-1']").disabled = first;
    document.querySelector("[data-turn='1']").disabled = last;
    sessionStorage.setItem(place_, flip.first);
    if (seen !== flip.at && open && !changed()) close();
    seen = flip.at;
  }, false);
  flip.book.append(pages);
  const start = Math.min(+sessionStorage.getItem(place_) || 0, flip.pages.length - 1);
  flip.show(flip.wide ? Math.floor((start + 1) / 2) : start);
  async function leaf() {                    // after a change: the old picture stays until the new one is there
    const fresh = addresses(), now = flip.at;
    flip.pages = fresh;
    sheets().forEach((sheet, i) => { sheet.classList.toggle("right", !flip.wide || i % 2 === 0); sheet.classList.toggle("shown", flip.sides(now).includes(fresh[i])); });
    await Promise.all(flip.sides(now).filter(Boolean).map(src => { const i = new Image(); i.src = src; return i.decode().catch(() => {}); }));
    if (flip.pages === fresh && flip.at === now && !flip.finish) flip.show(now);
  }
  document.querySelectorAll("[data-turn]").forEach(b => b.addEventListener("click", () => flip.turn(+b.dataset.turn)));
  document.addEventListener("keydown", e => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (step && !e.target.closest("input, textarea, select, dialog, .frame")) { e.preventDefault(); flip.turn(step); }
  });

  function redraw(html) {
    const fresh = document.createElement("template");
    fresh.innerHTML = html;
    for (const unit of [...fresh.content.querySelectorAll(".unit")]) $(unit.id)?.replaceWith(unit);
    $("undo").disabled = false;
    $("ready")?.remove();                   // that file no longer matches the pages
    mark();
    leaf();
  }

  // --- words
  const measure = () => {
    const limit = +open.room;
    room.textContent = limit ? `${field.value.length} characters. About ${limit} fit here.` : "";
  };
  async function saveWords() {
    if (!open || open.kind !== "words" || field.value === open.before) return true;
    const target = open, value = field.value;
    const reply = await post(url(target, "text"), { slot: target.slot, value });
    if (!reply.ok) { error.textContent = reply.error; return false; }
    target.before = value;
    redraw(reply.text);
    const bad = find(target)?.classList.contains("bad");
    error.textContent = bad ? "This text is too long for its place. Shorten it, otherwise the page cannot be printed." : "";
    $("shorten").hidden = !bad;
    return !bad;
  }
  async function propose(button, shorter) {
    const target = open;
    button.disabled = true;
    error.textContent = "";
    const reply = await post(url(target, "rewrite"), { slot: target.slot, value: field.value, shorter: shorter ? "1" : "" });
    button.disabled = false;
    if (open !== target) return;
    if (!reply.ok) { error.textContent = reply.error; return; }
    field.value = reply.data.text;
    measure();
    error.textContent = "";
    room.textContent += " Save to keep this version.";
  }
  function openWords(spot) {
    open = { kind: "words", unit: spot.closest(".unit").id, slot: spot.dataset.slot, before: spot.dataset.value, room: spot.dataset.room };
    $("label").textContent = spot.dataset.label;
    field.value = open.before;
    field.placeholder = spot.dataset.dummy ? "Saved empty, this place stays empty." : "";
    field.rows = open.slot === "body" ? 12 : spot.dataset.long ? 4 : 2;
    const bad = spot.classList.contains("bad");
    error.textContent = bad ? "This text is too long for its place." : "";
    $("shorten").hidden = !bad;
    measure();
    picture.hidden = true;
    words.hidden = false;
    mark();
    field.focus();
  }
  field.addEventListener("input", measure);
  words.addEventListener("submit", async e => { e.preventDefault(); if (open.before === "" && !field.value) open.before = null; if (await queue(saveWords)) close(); });
  $("shorten").addEventListener("click", e => propose(e.target, true));
  $("rewrite")?.addEventListener("click", e => propose(e.target, false));

  // --- photographs: the same crop arithmetic as the server (apps/rendering/images.py)
  const crop = () => {
    const { w, h, ratio } = open;
    let cw = w / h > ratio ? h * ratio : w, ch = w / h > ratio ? h : w / ratio;
    cw /= open.zoom; ch /= open.zoom;
    const left = Math.min(Math.max(open.x * w - cw / 2, 0), w - cw), top = Math.min(Math.max(open.y * h - ch / 2, 0), h - ch);
    return { left, top, cw, ch };
  };
  function place() {
    const { left, top, cw, ch } = crop(), scale = frame.clientWidth / cw;
    img.style.width = `${open.w * scale}px`;
    img.style.transform = `translate(${-left * scale}px, ${-top * scale}px)`;
    const ppi = Math.round(cw / (open.mm / 25.4)), target = +pages.dataset.ppi;
    $("ppi").textContent = ppi < target ? `${ppi} pixels per inch at this size. ${target} are recommended for print.` : `${ppi} pixels per inch at this size: sharp in print.`;
    $("ppi").className = ppi < target ? "problem" : "";
  }
  function move(dx, dy) {                    // in pixels on the screen
    const { left, top, cw, ch } = crop(), scale = frame.clientWidth / cw;
    open.x = (Math.min(Math.max(left - dx / scale, 0), open.w - cw) + cw / 2) / open.w;
    open.y = (Math.min(Math.max(top - dy / scale, 0), open.h - ch) + ch / 2) / open.h;
    open.moved = true;
    place();
  }
  function openPhoto(spot) {
    const d = spot.dataset;
    open = { kind: "photo", unit: spot.closest(".unit").id, slot: d.slot, asset: d.asset, ratio: +d.ratio, w: +d.w, h: +d.h, mm: +d.mm,
             x: +d.x, y: +d.y, zoom: +d.zoom, moved: false, told: d.words };
    $("photo-words").value = d.words;
    $("picture-name").textContent = d.name;
    $("picture-error").textContent = "";
    tray.hidden = true;
    words.hidden = true;
    picture.hidden = false;
    const width = Math.min(picture.clientWidth - 36, 260 * open.ratio);
    frame.style.width = `${width}px`;
    frame.style.height = `${width / open.ratio}px`;
    img.src = picture.dataset.large.replace(/[^/]+\.jpg$/, `${open.asset}.jpg?size=large`);
    zoom.value = open.zoom;
    place();
    mark();
  }
  let drag = null;
  frame.addEventListener("pointerdown", e => { drag = [e.clientX, e.clientY]; frame.setPointerCapture(e.pointerId); });
  frame.addEventListener("pointermove", e => { if (drag) { move(e.clientX - drag[0], e.clientY - drag[1]); drag = [e.clientX, e.clientY]; } });
  for (const name of ["pointerup", "pointercancel"]) frame.addEventListener(name, () => { drag = null; });
  frame.addEventListener("keydown", e => {
    const step = { ArrowLeft: [8, 0], ArrowRight: [-8, 0], ArrowUp: [0, 8], ArrowDown: [0, -8] }[e.key];
    if (step) { e.preventDefault(); move(...step); }
  });
  zoom.addEventListener("input", () => { open.zoom = +zoom.value; open.moved = true; place(); });
  const sendPhoto = fields => queue(async () => {
    const reply = await post(url(open, "photo"), { slot: open.slot, ...fields });
    if (!reply.ok) { $("picture-error").textContent = reply.error; return false; }
    redraw(reply.text);
    $("picture-error").textContent = reply.note;
    return true;
  });
  const savePhoto = async () => {            // its place in the frame and its words, whichever were changed
    const words = $("photo-words").value;
    if (open.moved && !await sendPhoto({ x: open.x.toFixed(5), y: open.y.toFixed(5), zoom: open.zoom })) return false;
    open.moved = false;
    if (words === open.told) return true;
    if (!await sendPhoto({ words })) return false;
    open.told = words;
    return !$("picture-error").textContent;
  };
  picture.addEventListener("submit", async e => {
    e.preventDefault();
    if (await savePhoto()) close();
  });
  $("picture-cancel").addEventListener("click", close);
  $("replace").addEventListener("click", async () => {
    tray.hidden = !tray.hidden;
    if (tray.hidden) return;
    tray.textContent = "Loading…";
    const { photos } = await (await fetch(picture.dataset.photos)).json();
    tray.replaceChildren(...photos.filter(p => p.id !== open.asset).map(p => {
      const button = Object.assign(document.createElement("button"), { type: "button", title: p.used ? `${p.name}: change places` : p.name });
      button.append(Object.assign(document.createElement("img"), { src: p.thumb, alt: p.name, loading: "lazy" }));
      if (p.used) button.append(Object.assign(document.createElement("span"), { textContent: "in use" }));
      button.addEventListener("click", async () => { if (await sendPhoto({ asset: p.id })) openPhoto(find(open)); });
      return button;
    }));
    if (!tray.children.length) tray.textContent = "There are no other photos. Use Add photos above.";
  });

  document.addEventListener("click", async event => {
    const found = event.target.closest(".spot");
    if (!found) return;
    const next = { kind: found.classList.contains("words") ? "words" : "photo", unit: found.closest(".unit").id, slot: found.dataset.slot };
    if (changed()) {                        // keep what was being changed before going on
      const ok = open.kind === "words" ? await queue(saveWords) : await savePhoto();
      if (!ok && changed()) return;
    }
    const spot = find(next);
    if (spot) (next.kind === "words" ? openWords : openPhoto)(spot);
  });
  $("cancel").addEventListener("click", close);
  document.addEventListener("keydown", e => {
    if (!open) return;
    if (e.key === "Escape") close();
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) (open.kind === "words" ? words : picture).requestSubmit();
  });
  window.addEventListener("beforeunload", e => { if (changed()) e.preventDefault(); });
}

const ready = document.querySelector("[data-download]");
if (ready && !sessionStorage.getItem(ready.href)) {
  sessionStorage.setItem(ready.href, "1");   // once, not again on every reload
  ready.click();
}
