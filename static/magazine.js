import { post, upload } from "./api.js";
import { Flip } from "./flip.js";
import { Picker } from "./picker.js";

const $ = id => document.getElementById(id);

// --- the notices above the magazine are as wide as what it shows: the spread, or one page on a phone
const stage = $("stage");
if (stage) new ResizeObserver(() => document.querySelector("main").style.setProperty("--spread", `${stage.offsetWidth}px`)).observe(stage);


// --- more photographs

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
    flip.locked = !!open;                   // no leafing while a text or a photograph is being changed
    document.querySelectorAll(".turn").forEach(b => { b.inert = flip.locked; });
    document.querySelectorAll(".spot.active").forEach(s => s.classList.remove("active"));
    if (open) document.querySelectorAll(`#${CSS.escape(open.unit)} .spot.${open.kind}[data-slot="${open.slot}"]`).forEach(s => s.classList.add("active"));
  };
  const close = () => { open = null; words.hidden = picture.hidden = frame.hidden = true; mark(); };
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
    arrange();
  }, false);
  flip.book.append(pages);
  flip.book.addEventListener("transitionend", e => { if (e.target === flip.book) arrange(); });
  const start = Math.min(+sessionStorage.getItem(place_) || 0, flip.pages.length - 1);
  flip.show(flip.wide ? Math.floor((start + 1) / 2) : start);
  const there = images => Promise.race([Promise.all(images.map(i => i.decode().catch(() => {}))), new Promise(done => setTimeout(done, 2500))]);
  async function leaf() {                    // after a change: the old picture stays until the new one is there
    const fresh = addresses(), now = flip.at;
    flip.pages = fresh;
    sheets().forEach((sheet, i) => { sheet.classList.toggle("right", !flip.wide || i % 2 === 0); sheet.classList.toggle("shown", flip.sides(now).includes(fresh[i])); });
    await there(flip.sides(now).filter(Boolean).map(src => Object.assign(new Image(), { src })));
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
    const done = leaf();
    arrange();
    return done;
  }

  // --- the panels stand beside what they change, on the side with room for them
  const GAP = 14, EDGE = 8;
  function attach(panel, at, sides) {
    const view = window.visualViewport, w = panel.offsetWidth;
    let left = (view?.offsetLeft ?? 0) + EDGE, right = left + (view?.width ?? innerWidth) - 2 * EDGE;
    const top = (view?.offsetTop ?? 0) + EDGE;
    let bottom = top + (view?.height ?? innerHeight) - 2 * EDGE;
    const [back, on] = [...document.querySelectorAll(".turn")].map(b => b.getBoundingClientRect());     // never over the arrows:
    if (flip.wide) { left = Math.max(left, back.right); right = Math.min(right, on.left); }              // they stand at the sides,
    else bottom = Math.min(bottom, back.top - EDGE);                                                     // on a phone below the page
    if (panel === picture) panel.style.maxHeight = `${bottom - top}px`;
    const h = panel.offsetHeight;
    const within = (v, low, high) => Math.max(low, Math.min(v, high));
    const x = within((at.left + at.right - w) / 2, left, right - w), y = within((at.top + at.bottom - h) / 2, top, bottom - h);
    const spots = { right: [at.right + GAP, y], left: [at.left - GAP - w, y], below: [x, at.bottom + GAP], above: [x, at.top - GAP - h] };
    const fits = side => { const [a, b] = spots[side]; return a >= left && a + w <= right && b >= top && b + h <= bottom; };
    const side = [open.side, ...sides].find(s => s && fits(s)) ?? "";
    const [a, b] = spots[side] ?? [x, within(at.bottom - GAP - h, top, bottom - h)];       // no room anywhere: over its lower edge
    open.side = panel.dataset.side = side;
    panel.style.left = `${a}px`;
    panel.style.top = `${b}px`;
    const beside = side === "left" || side === "right";
    panel.style.setProperty("--tip", `${beside ? within((at.top + at.bottom) / 2 - b, 18, h - 18) : within((at.left + at.right) / 2 - a, 18, w - 18)}px`);
  }
  function arrange() {
    if (!open) return;
    const panel = open.kind === "words" ? words : picture;
    const spots = [...document.querySelectorAll(`#${CSS.escape(open.unit)} .shown .spot.${open.kind}[data-slot="${open.slot}"]`)];
    if (open.kind === "photo") {
      frame.hidden = !spots.length || !open.ready;
      if (spots.length) place();
    }
    const boxes = spots.map(s => s.getBoundingClientRect());
    if (!boxes.length) boxes.push(new DOMRect(0, innerHeight, innerWidth, 0));              // its page was turned: wait below
    const edge = (name, pick) => pick(...boxes.map(b => b[name]));
    attach(panel, { left: edge("left", Math.min), right: edge("right", Math.max), top: edge("top", Math.min), bottom: edge("bottom", Math.max) },
           open.kind === "words" ? ["right", "left", "below", "above"] : ["below", "above", "right", "left"]);
  }
  const watch = new ResizeObserver(arrange);
  [words, picture, stage].forEach(node => watch.observe(node));
  for (const name of ["resize", "scroll"]) window.visualViewport?.addEventListener(name, arrange);

  // --- words
  const measure = () => {
    const limit = +open.room;
    room.textContent = limit ? open.slot === "masthead" ? `${field.value.length} of at most ${limit} characters` : `${field.value.length} characters. About ${limit} fit here.` : "";
  };
  async function saveWords() {
    if (!open || open.kind !== "words" || field.value === open.before) return true;
    const target = open, value = field.value;
    const reply = await post(url(target, "text"), { slot: target.slot, value });
    if (!reply.ok) { error.textContent = reply.error; return false; }
    target.before = value;
    target.dummy = false;
    redraw(reply.text);
    if (open !== target) return true;
    const bad = find(target)?.classList.contains("bad");
    error.textContent = bad ? "This text is too long for its place. Shorten it, otherwise the page cannot be printed." : "";
    $("shorten").hidden = !bad;
    return !bad;
  }
  async function propose(button, shorter) {
    const target = open;
    button.disabled = true;
    button.setAttribute("aria-busy", "true");          // a spinner beside it: we are working
    error.textContent = "";
    const reply = await post(url(target, "rewrite"), { slot: target.slot, value: target.dummy && field.value === target.before ? "" : field.value, shorter: shorter ? "1" : "" });
    button.disabled = false;
    button.removeAttribute("aria-busy");
    if (open !== target) return;
    if (!reply.ok) { error.textContent = reply.error; return; }
    field.value = reply.data.text;
    measure();
    error.textContent = "";
    room.textContent += " Save to keep this version.";
  }
  function openWords(spot) {
    open = { kind: "words", unit: spot.closest(".unit").id, slot: spot.dataset.slot, before: spot.dataset.value, dummy: !!spot.dataset.dummy, room: spot.dataset.room };
    $("label").textContent = spot.dataset.label;
    if (open.slot === "masthead") field.maxLength = open.room; else field.removeAttribute("maxlength");
    field.value = open.before;
    field.placeholder = spot.dataset.dummy ? "Saved empty, this place stays empty." : "";
    field.rows = open.slot === "body" ? 12 : spot.dataset.long ? 4 : 2;
    const bad = spot.classList.contains("bad");
    error.textContent = bad ? "This text is too long for its place." : "";
    $("shorten").hidden = !bad;
    measure();
    picture.hidden = frame.hidden = true;
    words.hidden = false;
    mark();
    arrange();
    field.focus({ preventScroll: true });
    if (open.dummy) field.select();         // lorem ipsum: the first letter typed takes its place
  }
  field.addEventListener("input", measure);
  words.addEventListener("submit", async e => { e.preventDefault(); if (await queue(saveWords)) close(); });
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
  let scale = 1;                            // pixels on the screen for one of the photograph
  function place() {                        // the photograph itself lies on the page, with the words over it on top
    const halves = [...$(open.unit).querySelectorAll(".sheet")], shown = halves.filter(s => s.classList.contains("shown"));
    if (!shown.length) return;
    const W = shown[0].offsetWidth, H = shown[0].offsetHeight, from = shown[0].offsetLeft, [x, y, w, h] = open.box;
    const full = { x: from + (x - halves.indexOf(shown[0])) * W, y: y * H, w: w * W, h: h * H };
    const left = Math.max(full.x, from), top = Math.max(full.y, 0);
    const right = Math.min(full.x + full.w, from + shown.length * W), bottom = Math.min(full.y + full.h, H);
    frame.style.cssText = `left:${left}px;top:${top}px;width:${right - left}px;height:${bottom - top}px`;
    const cut = crop();
    scale = full.w / cut.cw;
    img.style.width = `${open.w * scale}px`;
    img.style.transform = `translate(${full.x - left - cut.left * scale}px, ${full.y - top - cut.top * scale}px)`;
    frame.querySelectorAll("i").forEach((over, i) => {
      over.hidden = !shown[i];
      if (!shown[i]) return;
      over.className = flip.wide && !shown[i].classList.contains("right") ? "left" : "right";
      over.style.cssText = `left:${from + i * W - left}px;top:${-top}px;width:${W}px;height:${H}px;--above:url("${above(shown[i])}")`;
    });
    const ppi = Math.round(cut.cw / (open.mm / 25.4)), target = +pages.dataset.ppi, poor = ppi < pages.dataset.soft;
    $("ppi").textContent = `${ppi} pixels per inch at this size.\n${poor ? `${target} are recommended for print.` : ppi < target ? "Good for print." : "Sharp in print."}`;
    $("ppi").className = poor ? "small poor" : "small fine";
  }
  const above = sheet => `${sheet.dataset.above}?slot=${encodeURIComponent(open.slot)}`;
  function move(dx, dy) {                    // in pixels on the screen
    const { left, top, cw, ch } = crop();
    open.x = (Math.min(Math.max(left - dx / scale, 0), open.w - cw) + cw / 2) / open.w;
    open.y = (Math.min(Math.max(top - dy / scale, 0), open.h - ch) + ch / 2) / open.h;
    open.moved = true;
    place();
  }
  function openPhoto(spot) {
    const d = spot.dataset;
    const photo = open = { kind: "photo", unit: spot.closest(".unit").id, slot: d.slot, asset: d.asset, ratio: +d.ratio, w: +d.w, h: +d.h, mm: +d.mm,
             box: d.box.split(" ").map(Number), x: +d.x, y: +d.y, zoom: +d.zoom, moved: false, told: d.caption ?? "", dummy: !!d.dummy, ready: false };
    $("photo-words").value = d.caption ?? "";
    $("telling").hidden = d.caption === undefined;             // the photo on the cover
    $("picture-error").textContent = "";
    tray.hidden = true;
    words.hidden = frame.hidden = true;
    picture.hidden = false;
    zoom.value = open.zoom;
    img.src = picture.dataset.large.replace(/[^/]+\.jpg$/, `${open.asset}.jpg?size=large`);
    mark();
    arrange();
    // The printed page stays in sight until the photograph and what lies over it are there to take its place.
    const layers = [...$(open.unit).querySelectorAll(".sheet.shown")].map(s => Object.assign(new Image(), { src: above(s) }));
    there([img, ...layers]).then(() => {
      if (open !== photo) return;
      photo.ready = true;
      arrange();
      if (!picture.contains(document.activeElement)) frame.focus({ preventScroll: true });
    });
  }
  const enlarge = to => {
    open.zoom = Math.min(Math.max(to, 1), 4);
    zoom.value = open.zoom;
    open.moved = true;
    place();
  };
  // One finger or the mouse moves the photograph, two fingers or the wheel enlarge it. None of it turns the page.
  const touching = new Map();
  let travelled = 0;
  const apart = () => { const [a, b] = [...touching.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]); };
  frame.addEventListener("pointerdown", e => {
    e.stopPropagation();
    if (!touching.size) travelled = 0;
    touching.set(e.pointerId, [e.clientX, e.clientY]);
    frame.setPointerCapture(e.pointerId);
  });
  frame.addEventListener("pointermove", e => {
    const last = touching.get(e.pointerId);
    if (!last || !open) return;
    const before = touching.size === 2 ? apart() : 0, dx = e.clientX - last[0], dy = e.clientY - last[1];
    travelled += Math.abs(dx) + Math.abs(dy);
    if (travelled < 5 && !open.moved) return;               // a trembling click changes nothing
    touching.set(e.pointerId, [e.clientX, e.clientY]);
    picture.classList.add("aside");
    if (before) enlarge(open.zoom * apart() / before); else move(dx, dy);
  });
  for (const name of ["pointerup", "pointercancel"]) frame.addEventListener(name, e => {
    e.stopPropagation();
    touching.delete(e.pointerId);
    if (touching.size) return;
    picture.classList.remove("aside");
    if (name === "pointerup" && travelled < 5)              // a click on words that lie over the photograph opens them
      document.elementsFromPoint(e.clientX, e.clientY).find(n => n.matches(".spot.words"))?.click();
  });
  frame.addEventListener("wheel", e => { e.preventDefault(); enlarge(open.zoom * Math.exp(-e.deltaY / 600)); }, { passive: false });
  frame.addEventListener("keydown", e => {
    const step = { ArrowLeft: [8, 0], ArrowRight: [-8, 0], ArrowUp: [0, 8], ArrowDown: [0, -8] }[e.key];
    if (step) { e.preventDefault(); move(...step); }
    if (e.key === "+" || e.key === "-") enlarge(open.zoom * (e.key === "+" ? 1.1 : 1 / 1.1));
  });
  $("photo-words").addEventListener("focus", e => { if (open?.dummy && e.target.value === open.told) e.target.select(); });
  zoom.addEventListener("input", () => enlarge(+zoom.value));
  const sendPhoto = fields => queue(async () => {
    if (!open) return false;
    const reply = await post(url(open, "photo"), { slot: open.slot, ...fields });
    if (!reply.ok) { $("picture-error").textContent = reply.error; return false; }
    await redraw(reply.text);               // the moved photograph stays on the page until the new page is there
    $("picture-error").textContent = reply.note;
    return true;
  });
  const savePhoto = async () => {            // its place in the frame and its words, whichever were changed
    const words = $("photo-words").value, target = open;
    if (target.moved && !await sendPhoto({ x: target.x.toFixed(5), y: target.y.toFixed(5), zoom: target.zoom })) return false;
    target.moved = false;
    if (words === target.told || open !== target) return true;
    if (!await sendPhoto({ words })) return false;
    target.told = words;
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
      button.addEventListener("click", async () => { if (await sendPhoto({ asset: p.id }) && open && find(open)) openPhoto(find(open)); });
      return button;
    }));
    if (!tray.children.length) tray.textContent = "There are no other photos. Use Add photos above.";
  });

  const keep = () => open.kind === "words" ? queue(saveWords) : savePhoto();
  // A click beside the panel puts it away and keeps what was changed. Text selected with the mouse may end out there: the
  // press counts, not only where it is let go. The buttons at the top that lead elsewhere do their own work.
  const INSIDE = ".editor, .frame, dialog, .bar form, .bar a";
  let pressed = null;
  document.addEventListener("pointerdown", e => { pressed = e.target.closest(INSIDE); }, true);
  async function leave(event) {
    if (!open || pressed || event.target.closest(INSIDE) || !event.target.isConnected) return;
    const target = open;
    if (changed() && !await keep()) return;  // not saved, or it does not fit: the panel stays and says so
    if (open === target) close();
  }

  document.addEventListener("click", async event => {
    const found = event.target.closest(".spot");
    if (!found) return leave(event);
    if (found.classList.contains("mark")) {   // the bar code: one click takes it off, Undo brings it back
      if (changed() && !await keep()) return;
      close();
      const reply = await post(found.dataset.remove);
      if (reply.ok) redraw(reply.text);
      return;
    }
    const next = { kind: found.classList.contains("words") ? "words" : "photo", unit: found.closest(".unit").id, slot: found.dataset.slot };
    if (changed()) {                        // keep what was being changed before going on
      const ok = await keep();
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
