import { post, send } from "./api.js";
import { Flip } from "./flip.js";
import { Picker } from "./picker.js";
import { Sending } from "./sending.js";
import { Spreads } from "./spreads.js";
import { hold, wait } from "./wait.js";

const $ = id => document.getElementById(id);



// --- more photographs

const adding = $("adding");
let counted = () => {};                      // a photograph that came from elsewhere on this page counts here too
if (adding) {
  const room = () => Math.max(adding.dataset.limit - adding.dataset.admitted, 0), why = () => `There is room for ${room()} more.`;
  const picker = new Picker(adding.querySelector("[data-picker]"), room(), 25, why());
  const turns = +adding.dataset.turns, said = $("turned");
  picker.changed = () => {                  // announced before the photos are sent
    const all = +adding.dataset.counted + picker.chosen.length;
    if (!turns) return;
    said.hidden = all <= turns;
    said.querySelector("p").textContent = `With these photos there are ${all}. Standard holds up to ${turns}, so choose Premium or fewer photos.`;
  };
  counted = all => {
    adding.dataset.admitted = $("admitted").textContent = all;
    Object.assign(picker, { limit: room(), why: why() });
  };
  const sending = new Sending(adding.dataset.upload, $("adding-told"));      // inside the dialog: what lies under it cannot be clicked
  $("add").addEventListener("click", () => adding.showModal());
  $("adding-close").addEventListener("click", () => adding.close());
  adding.addEventListener("close", () => sending.stop());          // Cancel or Esc: no more photos are sent, and nothing is made again
  $("adding-go").addEventListener("click", async event => {
    const files = picker.chosen, error = $("adding-error");
    error.textContent = files.length ? "" : "Choose some photos first.";
    if (!files.length) return;
    const larger = turns && !said.hidden && $("larger");
    if (larger && !larger.checked) { error.textContent = "Tick Premium, or choose fewer photos."; return; }
    event.target.disabled = true;
    const on = await sending.send(files, 1, (done, total) => { $("adding-status").textContent = `Uploading your photos... ${done} of ${total}`; });
    $("adding-status").textContent = "";
    if (!on) { event.target.disabled = false; return; }
    $("adding-close").disabled = true;
    const reply = await post(adding.dataset.build, larger ? { product: larger.value } : {});
    event.target.disabled = $("adding-close").disabled = false;
    if (reply.ok) location.href = reply.data.job; else if (reply.data?.choose) location.href = reply.data.choose; else error.textContent = reply.error;
  });
}

const asking = $("asking");                  // the details and the voice before the story is written
if (asking) {
  $("tell")?.addEventListener("click", () => asking.showModal());
  $("asking-close").addEventListener("click", () => asking.close());
  const tick = asking.querySelector("[name=captions]"), only = $("only-captions");      // the captions alone, without writing again
  if (only) tick.addEventListener("change", () => { only.hidden = tick.checked === tick.defaultChecked; });
}

const pages = $("pages");
if (pages) editing();

function editing() {
  const words = $("words"), field = words.elements.value, error = $("error"), room = $("room");
  const picture = $("picture"), frame = $("frame"), img = frame.querySelector("img"), tray = $("tray");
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
  const changed = () => open?.kind === "words" ? field.value !== open.before : open?.kind === "photo" && open.moved;

  // --- leafing through. The pages that can be changed lie on the open magazine and step aside while a sheet turns.
  const stage = $("stage"), place_ = `at:${location.pathname}`;
  const sheets = () => [...pages.querySelectorAll(".sheet")], addresses = () => sheets().map(s => s.querySelector("img").src);
  let seen = -1, spreads = null;
  const flip = new Flip(stage, addresses(), (shown, first, last) => {
    sheets().forEach((sheet, i) => {
      sheet.classList.toggle("shown", shown.includes(i + 1));
      sheet.classList.toggle("right", !flip.wide || i % 2 === 0);
    });
    $("where").textContent = `${shown.length > 1 ? `Pages ${shown[0]}-${shown[1]}` : `Page ${shown[0]}`} of ${flip.pages.length}`;
    $("count").textContent = `${shown.join("–")} of ${flip.pages.length}`;
    document.querySelector("[data-turn='-1']").disabled = first;
    document.querySelector("[data-turn='1']").disabled = last;
    sessionStorage.setItem(place_, flip.first);
    spreads?.show(Math.ceil(flip.first / 2));
    if (seen !== flip.at && open && !changed()) close();
    seen = flip.at;
    arrange();
  }, false);
  flip.rough = src => `${src}?size=small`;
  flip.book.append(pages);
  flip.book.addEventListener("transitionend", e => { if (e.target === flip.book) arrange(); });
  // A magazine opens at its cover. The page stays only through a reload and the steps made from the magazine itself (undo, photos, print).
  const from = document.referrer && new URL(document.referrer), here = performance.getEntriesByType("navigation")[0]?.type === "reload"
    || from && from.origin === location.origin && (from.pathname.startsWith(location.pathname) || from.pathname.startsWith("/job/"));
  const fresh = new URLSearchParams(location.search).has("cover");      // just made: at its cover, also after a reload of this address
  if (fresh) history.replaceState(history.state, "", location.pathname + location.search.replace(/[?&]cover=1/, "").replace(/^&/, "?") + location.hash);
  const asked = +new URLSearchParams(location.search).get("page") || 0;    // ?page=7: from a link that points at a page, once
  if (asked) history.replaceState(history.state, "", location.pathname + location.search.replace(/[?&]page=\d+/, "").replace(/^&/, "?") + location.hash);
  const start = asked ? Math.min(asked - 1, flip.pages.length - 1) : here && !fresh ? Math.min(+sessionStorage.getItem(place_) || 0, flip.pages.length - 1) : 0;
  flip.show(flip.wide ? Math.floor((start + 1) / 2) : start);
  // Opened, for the figures: once its cover is really on the screen, not when the page was prepared
  if (pages.dataset.opened && start === 0) {
    const cover = pages.querySelector(".sheet img");
    const seen = () => { if (document.visibilityState === "visible") { post(pages.dataset.opened, {}, false); delete pages.dataset.opened; return true; } };
    cover?.decode().catch(() => {}).then(() => { if (cover.complete && cover.naturalWidth && !seen()) document.addEventListener("visibilitychange", seen, { once: true }); });
  }
  const there = (images, most = 2500) => wait(Promise.race([Promise.all(images.map(i => i.decode().catch(() => {}))), new Promise(done => setTimeout(done, most))]));
  // --- to check before printing: one button beside Pages, a red octagon when something stops the print, else an orange circle,
  // with how many. The list puts what stops the print first, and leads to the photo or the words, lit for a moment.
  const issues = $("issues");
  if (issues) {
    const list = issues.querySelector("ul"), number = issues.querySelector(".n"), page = spot => +(spot.getAttribute("aria-label").match(/page (\d+)/)?.[1] || 1);
    const coming = document.querySelector("[data-originals] [data-coming]");
    const plural = (n, one, more) => `${n} ${n === 1 ? one : more}`;
    // what there is to check, by kind: [{kind, words, spots}], what stops the print first
    function found() {
      const photos = { stop: [], soft: [] }, seen = new Set(), busy = coming && !coming.hidden;
      for (const spot of pages.querySelectorAll(".spot.photo")) {
        const key = `${spot.closest(".unit")?.id}:${spot.dataset.slot}`;
        if (seen.has(key)) continue;                // once for a photo across the fold
        seen.add(key);
        if (spot.dataset.missing) { if (!busy) photos.stop.push(spot); }
        else if (spot.classList.contains("serious")) photos.soft.push(spot);     // under 150 PPI; from 150 it prints well
      }
      const words = [...pages.querySelectorAll(".spot.words.sample")], groups = [];
      const long = [...pages.querySelectorAll(".spot.words.bad")], review = [...pages.querySelectorAll(".spot.words.review:not(.bad)")], close = [...pages.querySelectorAll(".spot.words.crowded:not(.bad)")], faces = [...pages.querySelectorAll(".spot.words.covering:not(.bad)")];
      if (busy && pages.querySelector(".spot.photo[data-missing]")) groups.push({ kind: "busy", words: coming.textContent.trim(), spots: [] });
      if (photos.stop.length) groups.push({ kind: "stop", words: `${plural(photos.stop.length, "original is", "originals are")} missing. We cannot print without them.`, spots: photos.stop });
      if (photos.soft.length) groups.push({ kind: "heed", words: `${plural(photos.soft.length, "photo", "photos")} may look soft in print.`, spots: photos.soft });
      if (long.length) groups.push({ kind: "heed", words: `${plural(long.length, "text doesn't", "texts don't")} fit ${long.length === 1 ? "its" : "their"} place.`, spots: long });
      if (faces.length) groups.push({ kind: "heed", words: `${plural(faces.length, "text covers", "texts cover")} a face. Move the photo a little, or shorten the words.`, spots: faces });
      if (close.length) groups.push({ kind: "heed", words: `${plural(close.length, "text stands", "texts stand")} too close to another. Shorten ${close.length === 1 ? "it" : "them"} a little.`, spots: close });
      if (review.length) groups.push({ kind: "heed", words: `${plural(review.length, "text", "texts")} may no longer match ${review.length === 1 ? "its" : "their"} photos.`, spots: review });
      // the names, place and date the owner gave that no text names, by the signs the server knows them by (copy_editor.sign_of)
      const missing = unnamed();
      if (missing.length) groups.push({ kind: "heed", names: missing, spots: missing.map(() => home()).filter(Boolean),
        words: missing.length === 1 ? `“${missing[0]}” is not mentioned in any text.` : `${missing.length} of the names, places or dates you gave us are not mentioned in any text.` });
      // what the owner told us beside photographs that have since left the spread: to keep or take back in its chat
      const changed_ = [...pages.querySelectorAll(".unit[data-chat][data-stale]")];
      if (changed_.length && $("told-open")) groups.push({ kind: "heed", story: true, chat: true, check: true, spots: changed_,
        words: `On ${plural(changed_.length, "spread", "spreads")}, what you told us may no longer match the photos` });
      // a reminder, never a must: spreads whose words we wrote from the photographs alone, which the owner may tell us about
      const alone = [...pages.querySelectorAll(".unit[data-chat][data-written]:not([data-heard])")];
      if (alone.length && $("told-open")) groups.push({ kind: "tell", story: true, chat: true, spots: alone,
        words: `${plural(alone.length, "spread was", "spreads were")} written from the photos alone. Tell us about ${alone.length === 1 ? "it" : "them"}` });
      if (words.length) groups.push({ kind: "heed", spots: words, story: !issues.dataset.story,
        words: issues.dataset.story ? `${plural(words.length, "place has", "places have")} no words yet.` : `No story yet: ${plural(words.length, "place shows", "places show")} sample text.` });
      return groups;
    }
    const named = JSON.parse(issues.dataset.named || "[]");
    function unnamed() {
      if (!named.length) return [];
      const said = [...pages.querySelectorAll(".spot.words:not(.sample)")].map(s => s.dataset.value)
        .concat([...pages.querySelectorAll(".spot.photo[data-caption]:not([data-dummy])")].map(s => s.dataset.caption)).join(" ");
      const plain = said.toLowerCase().normalize("NFD").replace(/\p{Mn}/gu, ""), numbers = new Set(said.match(/\d+/g));
      return named.filter(n => n.digits ? !n.digits.every(d => numbers.has(d)) : n.root && !new RegExp(`(^|[^\\p{L}])${n.root}`, "u").test(plain)).map(n => n.thing);
    }
    // where a missing name would go: the first article's words, after the cover
    const home = () => { const inside = [...pages.querySelectorAll(".unit:not(:first-child) .spot.words:not(.empty)")]; return inside.find(s => "heads" in s.dataset) || inside.find(s => s.dataset.long) || inside[0] || pages.querySelector(".spot.words"); };
    function go(spot) {
      const at = sheets().indexOf(spot.closest(".sheet"));
      if (at >= 0) flip.show(flip.wide ? Math.floor((at + 1) / 2) : at);
      issues.classList.remove("unrolled");
      spot.classList.add("flagged");
      spot.scrollIntoView({ block: "center", behavior: "smooth" });
      setTimeout(() => spot.classList.remove("flagged"), 2400);
    }
    const open = new Set();                         // the groups unrolled, kept while the list is made again
    function show() {
      const groups = found(), stops = groups.some(g => g.kind === "stop");
      issues.hidden = !groups.length;
      issues.classList.toggle("stopping", stops);
      number.textContent = groups.length;
      issues.querySelector(".unroll").setAttribute("aria-label", `To check before printing: ${groups.length}`);
      list.replaceChildren(...groups.map(group => {
        const item = document.createElement("li"), head = document.createElement("button"), pill = document.createElement("span"), words = document.createElement("span");
        pill.className = "pill"; { const cut = group.words.lastIndexOf(" ") + 1, last = document.createElement("span"); last.className = "last"; last.textContent = group.words.slice(cut); words.append(group.words.slice(0, cut), last); }   // the last word holds its arrow, so the arrow never stands alone on a line
        pill.textContent = group.kind === "busy" ? "Saving" : group.story ? "Story" : group.spots[0]?.classList.contains("photo") ? "Photos" : "Text";
        head.type = "button"; head.className = group.kind; head.append(pill, words); item.append(head);
        if (group.spots.length) {
          const inner = document.createElement("ul"), key = group.words.replace(/^\d+ /, "");
          inner.hidden = !open.has(key);
          head.setAttribute("aria-expanded", String(!inner.hidden));
          head.addEventListener("click", () => { inner.hidden = !inner.hidden; head.setAttribute("aria-expanded", String(!inner.hidden)); open[inner.hidden ? "delete" : "add"](key); });
          inner.append(...group.spots.map((spot, i) => {
            const row = document.createElement("li"), button = document.createElement("button"), at = document.createElement("span"), what = document.createElement("span");
            at.className = "pill";
            if (group.chat) {                       // a spread: its pages, and its chat opened
              at.textContent = `${spot.dataset.label.includes("–") || spot.dataset.label.includes("-") ? "Pages" : "Page"} ${spot.dataset.label}`;
              what.textContent = group.check ? "Check what you told us" : "Tell us about them";
              button.type = "button"; button.className = group.kind; button.append(at, what);
              button.dataset.key = spot.id; button.dataset.group = key;
              button.addEventListener("click", () => { issues.classList.remove("unrolled"); document.dispatchEvent(new CustomEvent("tell", { detail: spot.id })); });
              row.append(button);
              return row;
            }
            at.textContent = `Page ${page(spot)}`;
            what.textContent = group.names ? `Add “${group.names[i]}” to these words` : spot.classList.contains("photo") ? `${spot.dataset.name}, ${spot.dataset.ppi} PPI` : spot.dataset.label;
            button.type = "button"; button.className = group.kind; button.append(at, what);
            button.dataset.key = group.names ? `name:${group.names[i]}` : `${spot.closest(".unit")?.id}:${spot.dataset.slot}`; button.dataset.group = key;
            button.addEventListener("click", () => go(spot));
            row.append(button);
            return row;
          }));
          item.append(inner);
        } else head.disabled = true;
        return item;
      }));
    }
    // the sign on a photo opens the list, not the photo
    pages.addEventListener("click", e => {
      if (!e.target.closest(".heed-mark")) return;
      e.preventDefault(); e.stopPropagation();
      const spot = e.target.closest(".spot.photo"), key = `${spot.closest(".unit")?.id}:${spot.dataset.slot}`;
      const group = list.querySelector(`[data-key="${CSS.escape(key)}"]`)?.dataset.group;
      if (group) open.add(group);
      show();
      if (!issues.classList.contains("unrolled")) issues.querySelector(".unroll").click();
      const row = list.querySelector(`[data-key="${CSS.escape(key)}"]`);
      if (row) { row.scrollIntoView({ block: "nearest" }); row.focus({ preventScroll: true }); row.classList.add("here"); setTimeout(() => row.classList.remove("here"), 2400); }
    }, true);
    // on a phone the list fills the screen beneath the bar; on a desktop it starts at its sign's left edge, moved left only as far as the window needs
    const under = () => {
      document.documentElement.style.setProperty("--under-bar", `${issues.closest(".bar").getBoundingClientRect().bottom}px`);
      const from = issues.getBoundingClientRect().left, wide = Math.min(580, innerWidth * .9);
      issues.style.setProperty("--issues-shift", `${Math.min(0, innerWidth - 16 - from - wide)}px`);
    };
    issues.querySelector(".unroll").addEventListener("click", under);
    addEventListener("resize", under);
    under();
    let soon = 0;
    const again = () => { clearTimeout(soon); soon = setTimeout(show, 150); };
    new MutationObserver(again).observe(pages, { childList: true, subtree: true, attributes: true, attributeFilter: ["data-heard", "data-stale"] });
    if (coming) new MutationObserver(again).observe(coming.closest("[data-originals]"), { attributes: true, childList: true, subtree: true, characterData: true });
    show();
    const address = new URLSearchParams(location.search);     // ?check=1: from the page where one pays, with the list open, once
    if (address.has("check")) {
      history.replaceState(history.state, "", location.pathname + location.search.replace(/[?&]check=1/, "").replace(/^&/, "?") + location.hash);
      if (!issues.hidden) setTimeout(() => { if (!issues.classList.contains("unrolled")) issues.querySelector(".unroll").click(); });
    }
  }

  async function leaf() {                    // after a change: the old picture stays until the new one is there
    const fresh = addresses(), now = flip.at;
    flip.pages = fresh;
    sheets().forEach((sheet, i) => { sheet.classList.toggle("right", !flip.wide || i % 2 === 0); sheet.classList.toggle("shown", flip.sides(now).includes(fresh[i])); });
    await there(flip.sides(now).filter(Boolean).map(src => Object.assign(new Image(), { src })));
    if (flip.pages === fresh && flip.at === now && !flip.finish) flip.show(now);
  }

  // --- all spreads beside the open one: go to them, move them
  const refused = text => {
    $("refused")?.remove();
    const note = document.createElement("div"), words = document.createElement("p"), shut = document.createElement("button");
    note.className = "toast"; note.id = "refused"; words.textContent = text;
    shut.type = "button"; shut.className = "shut"; shut.title = "Close"; shut.setAttribute("aria-label", "Close"); shut.textContent = "×";
    note.append(words, shut);
    $("toasts").append(note);
  };
  const settled = async () => {               // a text or a photograph that is being changed is kept first
    if (open && changed() && !await keep()) return false;
    if (open) close();
    return true;
  };
  const turnTo = async at => {
    if (!await settled()) return;
    rewriting.leave();
    spreads.fold();
    const now = Math.ceil(flip.first / 2);
    if (at === now) return;
    spreads.show(at);
    flip.travel(flip.wide ? at : Math.max(2 * at - 1, 0));
  };
  spreads = new Spreads($("spreads"), sheets, turnTo, async (address, fields, at) => await settled() && queue(async () => {
    const reply = await wait(post(address, fields));
    if (!reply.ok) { refused(reply.error); return; }
    flip.stop();
    const fresh = document.createElement("template");
    fresh.innerHTML = reply.text;
    // the pages are drawn when they are asked for: the old ones stay until those to be looked at are there
    const next = [...fresh.content.querySelectorAll(".sheet img")].map(i => i.getAttribute("src"));
    await there((at ? next.slice(2 * at - 1, 2 * at + 1) : next.slice(0, 1)).map(src => Object.assign(new Image(), { src })), 8000);
    pages.querySelectorAll(".unit").forEach(unit => unit.remove());
    pages.prepend(fresh.content);
    $("undo").disabled = false;
    $("ready")?.remove();                   // that file no longer matches the pages
    flip.at = flip.wide ? at : Math.max(2 * at - 1, 0);
    spreads.at = at;
    spreads.draw();
    await leaf();
  }));
  spreads.show(Math.ceil(flip.first / 2));

  // --- before the book: places where nobody has written anything yet
  const unwritten = () => sheets().map((sheet, i) => [i, [...sheet.querySelectorAll(".spot.words[data-dummy]")]]).filter(([, spots]) => spots.length);
  let warned = false, walked = -1;
  document.querySelector(".get")?.addEventListener("click", event => {
    const count = unwritten().reduce((n, [, spots]) => n + spots.length, 0);
    if (warned || !count) return;
    event.preventDefault();
    $("unwritten")?.remove();
    const button = event.currentTarget, note = document.createElement("div");
    note.className = "toast stay"; note.id = "unwritten";
    note.innerHTML = `<div><p></p><p class="ways"><button type="button">Show me</button><button type="button">Continue anyway</button></p></div><button type="button" class="shut" title="Close" aria-label="Close">×</button>`;
    const say = n => { note.querySelector("p").textContent = `${n === 1 ? "1 place is" : `${n} places are`} still empty, and will be empty in print.`; };
    say(count);
    const [show, on] = note.querySelectorAll(".ways button");
    show.addEventListener("click", async () => {                  // one spread after the other
      const rows = unwritten(), [at] = rows.find(([i]) => i > walked) ?? rows[0] ?? [];
      if (at === undefined) { note.remove(); return; }
      say(rows.reduce((n, [, spots]) => n + spots.length, 0));
      if (!await settled()) return;
      const open = flip.wide ? Math.ceil(at / 2) : at;
      walked = flip.wide ? 2 * open : at;
      spreads.show(Math.ceil(at / 2));
      if (flip.at !== open) flip.travel(open);
      pages.querySelectorAll(".unsaid").forEach(spot => spot.classList.remove("unsaid"));
      rows.filter(([i]) => i === at || flip.wide && Math.ceil(i / 2) === open).forEach(([, spots]) => spots.forEach(spot => spot.classList.add("unsaid")));
    });
    on.addEventListener("click", () => { warned = true; button.click(); });
    $("toasts").append(note);
  });
  document.querySelectorAll("[data-turn]").forEach(b => b.addEventListener("click", () => flip.turn(+b.dataset.turn)));
  document.addEventListener("keydown", e => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (step && !e.target.isContentEditable && !e.target.closest("input, textarea, select, dialog, .frame, [contenteditable]")) { e.preventDefault(); flip.turn(step); }
  });

  function redraw(html) {
    const fresh = document.createElement("template");
    fresh.innerHTML = html;
    for (const unit of [...fresh.content.querySelectorAll(".unit")]) $(unit.id)?.replaceWith(unit);
    $("undo").disabled = false;
    $("ready")?.remove();                   // that file no longer matches the pages
    mark();
    const done = leaf();
    spreads.draw();
    arrange();
    rewriting.watch();
    return done;
  }

  // --- the Proofreader sends the Writer a note: our words written for a photograph that has left a spread are written again for the photographs
  // now there, once the owner leaves that spread or pauses on it; the message says so, and its Undo brings the old words back.
  // The owner's own words are never rewritten (the server keeps to that too, and does nothing while a magazine is printed).
  const rewriting = (() => {
    const PAUSE = 8000, waiting = new Map(), tried = new Map();
    // a spread the owner told us about is not written again on its own: its text window offers to, with what was told
    const spotsOf = unit => unit.dataset.heard ? [] : [...unit.querySelectorAll('.spot[data-review="photo_gone"][data-ours]')];
    const flagged = unit => spotsOf(unit).map(s => s.dataset.finding).sort().join();
    const plural = (n, one, more) => `${n} ${n === 1 ? one : more}`;
    const pagesOf = spots => [...new Set(spots.map(s => /page (\S+):/.exec(s.getAttribute("aria-label") || "")?.[1]).filter(Boolean))];
    const named = pages => pages.length === 1 ? `page ${pages[0]}` : `pages ${pages.slice(0, -1).join(", ")} and ${pages.at(-1)}`;
    // the message at the bottom says, in numbers, what the list of things to check says: how many texts on how many pages, that
    // they are being updated, how far, and when it is done
    const batch = { units: new Set(), done: new Set(), texts: 0, pages: [], written: 0, on: [], failed: [] };
    const say = (text, undo) => {
      let note = $("renewed");
      if (!note) {
        note = document.createElement("div"); note.id = "renewed";
        note.innerHTML = `<div><p></p><p class="ways" hidden><button type="button">Undo</button></p></div><span class="mark" aria-hidden="true"></span><button type="button" class="shut" title="Close" aria-label="Close">×</button>`;
        note.querySelector(".ways button").addEventListener("click", () => { note.remove(); $("undo").click(); });
        $("toasts").append(note);
      }
      note.className = undo === undefined ? "toast stay" : "toast";       // it stays while the work goes on, and goes when it is done
      note.querySelector(".mark").className = undo === undefined ? "mark work" : batch.written ? "mark done" : "mark";     // a spinner, then a green tick
      note.querySelector("p").textContent = text;
      note.querySelector(".ways").hidden = !undo;
    };
    const pending = () => {
      const spots = [...waiting.keys()].flatMap(id => $(id) ? spotsOf($(id)) : []);
      return { texts: new Set(spots.map(s => s.dataset.finding)).size, pages: pagesOf(spots) };
    };
    const tell = () => {
      if (batch.units.size) {
        const left = batch.units.size - batch.done.size;
        if (left) { say(`Updating ${plural(batch.texts, "text", "texts")} on ${named(batch.pages)} to match the new photos: ${batch.done.size} of ${batch.units.size} ${batch.units.size === 1 ? "page" : "pages"} done...`); return; }
        // only what really changed is said, and Undo is offered for nothing else
        const { written, on, failed } = batch, one = batch.units.size === 1;
        const sorry = failed.length ? `We couldn’t update the texts on ${named(failed)} just now. You can change them by clicking them.` : "";
        if (written) say(`Done: we updated ${plural(written, "text", "texts")} on ${named(on)} to match the new photos.${sorry && ` ${sorry}`}`, one);
        else if (sorry) say(sorry, false);
        else $("renewed")?.remove();
        Object.assign(batch, { units: new Set(), done: new Set(), texts: 0, pages: [], written: 0, on: [], failed: [] });
        return;
      }
      const { texts, pages } = pending();
      if (texts) say(`${plural(texts, "text", "texts")} on ${named(pages)} may no longer match ${texts === 1 ? "its" : "their"} photos. We’ll rewrite ${texts === 1 ? "it" : "them"} for the new photos as soon as you stop changing ${pages.length === 1 ? "this page" : "these pages"}.`);
    };
    const now = id => {
      clearTimeout(waiting.get(id)); waiting.delete(id);
      const unit = $(id), found = unit && flagged(unit);
      if (found && tried.get(id) !== found && !batch.units.has(id)) {
        const spots = spotsOf(unit);
        batch.units.add(id); batch.texts += new Set(spots.map(s => s.dataset.finding)).size;
        batch.pages = [...new Set([...batch.pages, ...pagesOf(spots)])];
        tell();
      }
      return queue(async () => {
        const unit = $(id), found = unit && flagged(unit);
        const finish = () => { if (batch.units.has(id)) { batch.done.add(id); tell(); } };
        if (!found || tried.get(id) === found) { finish(); return; }
        if (open?.unit === id) { batch.units.delete(id); later(id); return; }          // not under the owner's hands
        tried.set(id, found);
        const mine = pagesOf(spotsOf(unit)), reply = await post(unit.dataset.renew, {});
        if (reply.ok && reply.status !== 204 && reply.text) {
          batch.written += +(/\d+/.exec(reply.note)?.[0] ?? 1);
          batch.on = [...new Set([...batch.on, ...mine])];
          await redraw(reply.text);
        } else batch.failed = [...new Set([...batch.failed, ...mine])];
        finish();
      });
    };
    const later = id => { clearTimeout(waiting.get(id)); waiting.set(id, setTimeout(() => now(id), PAUSE)); if (!batch.units.size) tell(); };
    const watch = () => pages.querySelectorAll(".unit").forEach(unit => {
      const found = flagged(unit);
      if (found && tried.get(unit.id) !== found && !batch.units.has(unit.id)) later(unit.id);
    });
    const leave = () => [...waiting.keys()].forEach(now);
    const pause = () => [...waiting.keys()].forEach(id => { clearTimeout(waiting.get(id)); waiting.set(id, setTimeout(() => now(id), PAUSE)); });     // the owner is still at work: the pause starts again
    ["pointerdown", "keydown"].forEach(type => document.addEventListener(type, pause, true));
    document.addEventListener("click", e => { if (e.target.closest("[data-turn]")) leave(); }, true);
    document.addEventListener("keydown", e => { if (e.key === "ArrowLeft" || e.key === "ArrowRight") leave(); }, true);
    return { watch, leave };
  })();

  // --- the panels stand beside what they change, on the side with room for them
  const GAP = 14, EDGE = 8;
  function attach(panel, at, sides) {
    const view = window.visualViewport, w = panel.offsetWidth;
    let left = (view?.offsetLeft ?? 0) + EDGE, right = left + (view?.width ?? innerWidth) - 2 * EDGE;
    const top = (view?.offsetTop ?? 0) + EDGE;
    let bottom = top + (view?.height ?? innerHeight) - 2 * EDGE;
    if (panel === picture && !flip.wide) {  // on a phone always at the foot of the screen, over the arrows and the Pages button
      bottom += EDGE - 5;
      panel.style.maxHeight = `${bottom - top}px`;
      panel.style.left = `${(left + right - w) / 2}px`;
      panel.style.top = `${bottom - panel.offsetHeight}px`;
      open.side = panel.dataset.side = "";
      document.body.style.setProperty("--lift", `${innerHeight - bottom + panel.offsetHeight + EDGE}px`);      // messages stand above it
      return;
    }
    if (panel === words && !flip.wide) {    // on a phone across the top of the screen; it grows with its words, but ends above the keyboard
      panel.style.left = `${left}px`;
      panel.style.top = `${top}px`;
      open.side = panel.dataset.side = "";
      const box = writing();
      const most = Math.max(60, bottom - top - (panel.offsetHeight - box.offsetHeight));     // the visual viewport ends at the keyboard
      box.style.maxHeight = `${most}px`;
      box.style.height = "auto";
      box.style.height = `${Math.min(box.scrollHeight + box.offsetHeight - box.clientHeight, most)}px`;
      return;
    }
    if (panel === words) writing().style.height = writing().style.maxHeight = "";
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

  // --- words. Every text but the magazine's name is written here, its words bold, italic or underlined at will (B, I, U on
  // what is selected), and saved as before with <b>, <i> and <u> around them (apps/rendering/text.py TAG). Running text is
  // written paragraph by paragraph, each a paragraph or a subheading: one paragraph a line, a subheading's beginning "## ".
  const rich = $("rich"), kinds = $("kinds"), HEAD = "## ", MARKS = { B: "b", STRONG: "b", I: "i", EM: "i", U: "u" };
  const writing = () => (open?.rich ? rich : field);
  document.execCommand("defaultParagraphSeparator", false, "p");
  document.execCommand("styleWithCSS", false, false);
  function marked(into, line) {             // the words of one line, with their styles: only b, i and u, never other markup
    const stack = [into];
    for (const part of line.split(/(<\/?[biu]>)/i)) {
      const tag = /^<(\/?)([biu])>$/i.exec(part);
      if (!tag) { if (part) stack.at(-1).append(part); continue; }
      if (!tag[1]) { const node = document.createElement(tag[2].toLowerCase()); stack.at(-1).append(node); stack.push(node); }
      else if (stack.length > 1) stack.pop();
    }
    return into;
  }
  function render(value) {
    const lines = open?.heads ? value.split("\n") : [value];
    rich.replaceChildren(...lines.map(line => {
      const head = open?.heads && line.startsWith(HEAD), block = document.createElement(head ? "h4" : "p");
      line.replace(head ? HEAD : "", "").split("\n").forEach((part, n) => { if (n) block.append(document.createElement("br")); marked(block, part); });
      if (!line.trim() || /\n$/.test(line)) block.append(document.createElement("br"));       // an empty line shows, and holds the caret
      return block;
    }));
  }
  function plain(node) {                    // the words as typed, with their styles: a line break kept, never the style's capitals
    if (node.nodeType === Node.TEXT_NODE) return node.textContent;
    if (node.nodeName === "BR") return "\n";
    let inner = [...node.childNodes].map(plain).join("");
    const look = node.style ?? {}, wraps = [MARKS[node.nodeName], +look.fontWeight >= 600 || look.fontWeight === "bold" ? "b" : "",
      look.fontStyle === "italic" ? "i" : "", /underline/.test(look.textDecoration ?? "") ? "u" : ""];
    for (const tag of new Set(wraps.filter(Boolean))) if (inner.trim()) inner = `<${tag}>${inner}</${tag}>`;
    return /^(P|DIV|H4)$/.test(node.nodeName) && node.parentNode !== rich ? inner + "\n" : inner;
  }
  function written() {                      // the paragraphs as the magazine reads them: every Enter kept, empty lines too
    const lines = [];
    let inline = "";
    const put = (text, head) => {           // a block ends on its own: the last line break of it only shows the caret
      for (const line of text.replace(/\n$/, "").split("\n")) {
        const clean = line.replace(/[ \t\u00a0]+/g, " ").trim();
        lines.push(clean && head ? HEAD + clean : clean);
      }
    };
    for (const node of rich.childNodes) {
      if (/^(P|DIV|H4)$/.test(node.nodeName)) {
        if (inline) put(inline, false);
        inline = "";
        put(plain(node), open?.heads && node.nodeName === "H4");
      } else inline += plain(node);
    }
    if (inline) put(inline, false);
    while (lines.length && !lines[0]) lines.shift();
    while (lines.length && !lines.at(-1)) lines.pop();
    return lines.join("\n");
  }
  const blockAt = () => {                   // the paragraph the caret stands in
    const at = getSelection().anchorNode;
    if (!at || !rich.contains(at)) return null;
    let node = at;
    while (node.parentNode && node.parentNode !== rich) node = node.parentNode;
    return node === rich ? null : node;
  };
  const shown = () => {
    const head = blockAt()?.nodeName === "H4";
    kinds.querySelectorAll("button[data-kind]").forEach(b => b.setAttribute("aria-pressed", String((b.dataset.kind === "h") === head)));
    kinds.querySelectorAll("button[data-mark]").forEach(b => b.setAttribute("aria-pressed", String(document.queryCommandState(b.dataset.mark))));
    const { chosen } = cased();               // Aa lit while the words selected (or all of them) are in capitals
    kinds.querySelector("button[data-case]")?.setAttribute("aria-pressed", String(/\p{L}/u.test(chosen) && chosen === chosen.toUpperCase()));
  };
  const typed = () => { field.value = written(); measure(); if (!flip.wide) arrange(); shown(); };
  rich.addEventListener("input", typed);
  document.addEventListener("selectionchange", () => { if (open?.rich && rich.contains(getSelection().anchorNode)) shown(); });
  rich.addEventListener("keydown", e => {   // a title or a caption is one paragraph: Enter only breaks the line
    if (e.key === "Enter" && !open?.heads) { e.preventDefault(); document.execCommand("insertLineBreak"); }
  });
  function cased() {                        // the words Aa changes: those selected, or all of them
    const selection = getSelection();
    let range = selection.rangeCount && rich.contains(selection.anchorNode) ? selection.getRangeAt(0) : null;
    if (!range || range.collapsed) { range = document.createRange(); range.selectNodeContents(rich); }
    const texts = [], walker = document.createTreeWalker(rich, NodeFilter.SHOW_TEXT);
    for (let node; (node = walker.nextNode());) if (range.intersectsNode(node)) texts.push(node);
    const part = t => [t === range.startContainer ? range.startOffset : 0, t === range.endContainer ? range.endOffset : t.length];
    return { selection, range, texts, part, chosen: texts.map(t => t.textContent.slice(...part(t))).join("") };
  }
  function recased() {                      // Aa: the words selected (or all of them) in capitals, or back to normal letters
    const { selection, range, texts, part, chosen } = cased();
    if (!/\p{L}/u.test(chosen)) return;
    const upper = chosen !== chosen.toUpperCase();          // any small letter: all in capitals; otherwise normal letters
    const [start, startAt, end, endAt] = [range.startContainer, range.startOffset, range.endContainer, range.endOffset];
    let after = !texts.length || !texts[0].textContent.slice(0, part(texts[0])[0]).trim();     // a sentence begins here
    for (const t of texts) {
      const [from, to] = part(t), before = t.textContent.slice(0, from);
      const first = t === texts[0] ? after : after || !t.previousSibling && /^(P|H4)$/.test(t.parentNode.nodeName);
      let words = t.textContent.slice(from, to);
      if (upper) words = words.toUpperCase();
      else {
        words = words.toLowerCase().replace(/(^|[.!?]\s+)(\p{L})/gu, (m, gap, letter, at) => gap || at === 0 && first ? gap + letter.toUpperCase() : m);
      }
      t.textContent = before + words + t.textContent.slice(to);
      after = /[.!?]\s*$/.test(words);
    }
    try { const again = document.createRange(); again.setStart(start, startAt); again.setEnd(end, endAt); selection.removeAllRanges(); selection.addRange(again); } catch {}
    typed();
  }
  kinds.addEventListener("mousedown", e => e.preventDefault());          // the caret stays in the words
  kinds.addEventListener("click", e => {
    if (e.target.closest("button[data-case]")) { rich.focus(); recased(); return; }
    const mark = e.target.closest("button[data-mark]");
    if (mark) {                             // bold, italic or underlined: the words selected, or those typed next
      if (!rich.contains(getSelection().anchorNode)) rich.focus();
      document.execCommand(mark.dataset.mark);
      typed();
      return;
    }
    const button = e.target.closest("button[data-kind]");
    if (!button) return;
    let block = blockAt();
    if (!block) { rich.focus(); block = blockAt(); }
    if (!block) {                           // nothing written yet: the first paragraph, of this kind
      block = document.createElement("p");
      block.append(document.createElement("br"));
      rich.append(block);
    }
    const kind = button.dataset.kind === "h" ? "H4" : "P";
    if (block.nodeType === Node.TEXT_NODE || block.nodeName !== kind) {
      const into = document.createElement(kind);
      if (block.nodeType === Node.TEXT_NODE) into.textContent = block.textContent;
      else into.append(...block.childNodes);
      if (!into.firstChild) into.append(document.createElement("br"));
      block.replaceWith(into);
      const range = document.createRange();
      range.selectNodeContents(into);
      range.collapse(false);
      getSelection().removeAllRanges();
      getSelection().addRange(range);
    }
    rich.focus();
    typed();
  });
  $("choices").addEventListener("click", e => {
    const button = e.target.closest("button");
    if (!button) return;
    render(button.textContent);
    $("choices").querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b === button)));
    typed();
  });
  rich.addEventListener("paste", e => {    // only the words: each line of them a paragraph
    e.preventDefault();
    const lines = (e.clipboardData?.getData("text/plain") ?? "").replace(/\r\n?/g, "\n").split("\n");
    lines.forEach((line, n) => {
      if (n) document.execCommand(open?.heads ? "insertParagraph" : "insertLineBreak");
      if (line) document.execCommand("insertText", false, line);
    });
  });
  const measure = () => {
    const limit = +open.room;
    const count = field.value.replace(/<\/?[biu]>/gi, "").length;      // the words, not the marks of their styles
    room.textContent = limit ? open.slot === "masthead" ? `${count} of at most ${limit} characters` : `${count} characters. About ${limit} fit here.` : "";
  };
  async function saveWords() {               // emptied (Leave it empty): saved even where it was blind text, so nothing is missing
    if (!open || open.kind !== "words" || field.value === open.before && !(open.emptied && field.value === "")) return true;
    const target = open, value = field.value;
    const reply = await wait(post(url(target, "text"), { slot: target.slot, value }));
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
    const target = open, said = error.textContent;
    button.disabled = true;
    button.setAttribute("aria-busy", "true");          // a spinner beside it: we are working
    error.textContent = "";
    const reply = await post(url(target, "rewrite"), { slot: target.slot, value: target.dummy && field.value === target.before ? "" : field.value, shorter: shorter ? "1" : "" });
    button.disabled = false;
    button.removeAttribute("aria-busy");
    if (open !== target) return;
    if (!reply.ok) { error.textContent = reply.error; return; }
    if (!reply.data.text) { error.textContent = said; return; }       // nothing usable came back: all stays as it was
    field.value = reply.data.text;
    if (target.rich) render(field.value);
    measure();
    error.textContent = "";
    room.textContent += " Save to keep this version.";
  }
  function openWords(spot) {
    open = { kind: "words", unit: spot.closest(".unit").id, slot: spot.dataset.slot, before: spot.dataset.value, dummy: !!spot.dataset.dummy, room: spot.dataset.room, heads: !!spot.dataset.heads };
    open.rich = open.slot !== "masthead";   // the name of the magazine keeps its own lettering
    $("label").textContent = spot.dataset.label;
    if (open.slot === "masthead") field.maxLength = open.room; else field.removeAttribute("maxlength");
    field.value = open.before;
    field.placeholder = spot.dataset.hint ?? "";
    field.hidden = open.rich;
    rich.hidden = kinds.hidden = !open.rich;
    kinds.querySelectorAll("button[data-kind]").forEach(b => { b.hidden = !open.heads; });
    rich.classList.toggle("short", !open.heads);
    rich.classList.toggle("as-written", spot.dataset.heads !== "upper");    // its subheadings as the page sets them: in capitals only where it does
    if (open.rich) { render(open.before); rich.dataset.placeholder = spot.dataset.hint ?? ""; shown(); }
    const options = spot.dataset.choices ? spot.dataset.choices.split("|") : [];     // a badge's title: one of these, or another
    $("choices").replaceChildren(...options.map(text => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = text;
      b.setAttribute("aria-pressed", String(text === open.before));
      return b;
    }));
    $("choices").hidden = !options.length;
    $("leave").hidden = open.slot === "masthead";      // the name of the magazine is never empty
    open.why = spot.dataset.why || "";                  // written for a photo no longer here: say so, and offer Keep it
    $("why").textContent = open.why;
    $("why").hidden = $("keep").hidden = !open.why;
    if ($("rewrite")) $("rewrite").textContent = open.dummy ? "Let us write it" : "Let us rewrite it";
    const unitOf = spot.closest(".unit"), ourWords = !!(spot.dataset.ours || spot.dataset.dummy);
    if ($("rewrite")) $("rewrite").hidden = !!unitOf.dataset.chat;        // a spread with a chat is written again from it, not text by text
    if ($("told-check")) {                                                  // what was told about these pages, or the chat to tell it
      $("told-check").hidden = !(unitOf.dataset.chat && ourWords);
      $("told-check").textContent = unitOf.dataset.heard ? "Check what I told you" : "Tell us about these pages";
    }
    if ($("told-again")) $("told-again").hidden = !(unitOf.dataset.heard && ourWords && open.why);   // a photo moved here: written again with it
    field.rows = open.slot === "body" ? 12 : spot.dataset.long ? 4 : 2;
    const bad = spot.classList.contains("bad");
    error.textContent = bad ? "This text is too long for its place." : "";
    $("shorten").hidden = !bad;
    measure();
    picture.hidden = frame.hidden = true;
    words.hidden = false;
    mark();
    arrange();
    writing().focus({ preventScroll: true });
  }
  field.addEventListener("input", measure);
  field.addEventListener("input", () => { if (!flip.wide) arrange(); });      // on a phone the box grows with what is written
  words.addEventListener("submit", async e => { e.preventDefault(); if (await queue(saveWords)) close(); });
  // Leave it empty: the box emptied, and Save leaves nothing there: not printed, never missing, the words around close up.
  // Cancel brings the words back; once saved, Undo does.
  $("leave").addEventListener("click", () => {
    field.value = "";
    if (open.rich) render("");
    open.emptied = true;
    measure();
    writing().focus();
  });
  // Keep it: the text stays as it is for the photos now beside it, and leaves the list of what to check
  $("keep").addEventListener("click", async () => {
    const target = open;
    const reply = await wait(post(url(target, "keep"), { slot: target.slot }));
    if (!reply.ok) { error.textContent = reply.error; return; }
    redraw(reply.text);
    if (open === target) { $("why").hidden = $("keep").hidden = true; open.why = ""; }
  });
  $("told-check")?.addEventListener("click", async () => {
    const id = open.unit;
    if (changed() && !await keep()) return;
    close();
    document.dispatchEvent(new CustomEvent("tell", { detail: id }));
  });
  $("told-again")?.addEventListener("click", async () => {
    const id = open.unit;
    if (changed() && !await keep()) return;
    close();
    document.dispatchEvent(new CustomEvent("tell-write", { detail: id }));
  });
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
  // The photograph as it is on disk; turned and mirrored here, so that what is seen is what Save keeps.
  const source = new Image();
  async function orient(photo) {
    await source.decode().catch(() => {});
    if (open !== photo || !source.naturalWidth) return;
    const old = img.src.startsWith("blob:") ? img.src : "";
    if (!photo.turn && !photo.mirror) img.src = source.src;
    else {
      const [w, h] = photo.turn % 180 ? [source.naturalHeight, source.naturalWidth] : [source.naturalWidth, source.naturalHeight];
      const canvas = Object.assign(document.createElement("canvas"), { width: w, height: h }), c = canvas.getContext("2d");
      c.translate(w / 2, h / 2);
      if (photo.mirror) c.scale(-1, 1);      // turned first, then mirrored, as the print is made
      c.rotate(photo.turn * Math.PI / 180);
      c.drawImage(source, -source.naturalWidth / 2, -source.naturalHeight / 2);
      const blob = await new Promise(done => canvas.toBlob(done, "image/jpeg", .9));
      if (open !== photo) return;
      img.src = URL.createObjectURL(blob);
    }
    await img.decode().catch(() => {});
    if (old) URL.revokeObjectURL(old);
  }
  function openPhoto(spot) {
    const d = spot.dataset;
    const photo = open = { kind: "photo", unit: spot.closest(".unit").id, slot: d.slot, asset: d.asset, ratio: +d.ratio, w: +d.w, h: +d.h, mm: +d.mm,
             box: d.box.split(" ").map(Number), x: +d.x, y: +d.y, zoom: +d.zoom, turn: +d.rotation || 0, mirror: !!d.mirror, moved: false, ready: false };
    $("picture-error").textContent = "";
    tray.hidden = true;
    words.hidden = frame.hidden = true;
    picture.hidden = false;
    source.src = picture.dataset.large.replace(/[^/]+\.jpg$/, `${open.asset}.jpg?size=large`);
    const turned = orient(photo);
    mark();
    arrange();
    // The printed page stays in sight until the photograph and what lies over it are there to take its place.
    const layers = [...$(open.unit).querySelectorAll(".sheet.shown")].map(s => Object.assign(new Image(), { src: above(s) }));
    Promise.all([turned, there(layers)]).then(() => {
      if (open !== photo) return;
      photo.ready = true;
      arrange();
      if (!picture.contains(document.activeElement)) frame.focus({ preventScroll: true });
    });
  }
  const enlarge = to => {
    open.zoom = Math.min(Math.max(to, 1), 4);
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
  // The tools beside the photograph. Move is what a drag does anyway; the two Zooms take one step each; Rotate turns it a
  // quarter clockwise and Flip changes left and right over, both drawn here at once and saved with Save.
  $("move").addEventListener("click", () => frame.focus({ preventScroll: true }));
  $("zoom-in").addEventListener("click", () => enlarge(open.zoom * 1.15));
  $("zoom-out").addEventListener("click", () => enlarge(open.zoom / 1.15));
  $("rotate").addEventListener("click", async () => {
    const photo = open;
    Object.assign(photo, { turn: (photo.turn + 90) % 360, w: photo.h, h: photo.w, x: .5, y: .5, zoom: 1, moved: true });
    await orient(photo);
    if (open === photo) place();
  });
  $("flip").addEventListener("click", async () => {
    const photo = open;
    Object.assign(photo, { mirror: !photo.mirror, x: 1 - photo.x, moved: true });
    await orient(photo);
    if (open === photo) place();
  });
  const sendPhoto = fields => queue(async () => {
    if (!open) return false;
    const reply = await wait(post(url(open, "photo"), { slot: open.slot, ...fields }));
    if (!reply.ok) { $("picture-error").textContent = reply.error; return false; }
    await redraw(reply.text);               // the moved photograph stays on the page until the new page is there
    $("picture-error").textContent = reply.note;
    return true;
  });
  const savePhoto = async () => {            // its place in the frame and its words, whichever were changed
    const target = open;
    if (target.moved && !await sendPhoto({ x: target.x.toFixed(5), y: target.y.toFixed(5), zoom: target.zoom, turn: target.turn, mirror: target.mirror ? "1" : "" })) return false;
    target.moved = false;
    return true;
  };
  picture.addEventListener("submit", async e => {
    e.preventDefault();
    if (await savePhoto()) close();
  });
  // Another photograph in this place: one of the magazine, or a new one from the phone or the computer.
  let coming = null;                        // the place a new photograph is on its way to
  const bring = async (file, tile) => {
    const target = coming = open, said = tile.textContent;
    tile.lastChild.textContent = "Uploading...";
    tile.setAttribute("aria-busy", "true");
    tray.inert = true;
    const sent = await send(picture.dataset.upload, { file });
    const stopped = coming !== target;      // Cancel was pressed in the meantime
    if (!stopped) coming = null;
    tray.inert = false;
    tile.removeAttribute("aria-busy");
    tile.lastChild.textContent = said;
    if (!sent.ok) { if (!stopped) refused(sent.error); return; }
    fetch(picture.dataset.photos).then(r => r.json()).then(all => counted(all.admitted)).catch(() => {});
    if (stopped) return;
    await queue(async () => {
      const reply = await wait(post(url(target, "photo"), { slot: target.slot, asset: sent.data.id }));
      if (!reply.ok) { refused(reply.error); return false; }
      await redraw(reply.text);
      return true;
    });
    if (open === target && find(target)) openPhoto(find(target));
  };
  const elsewhere = () => {
    const tile = Object.assign(document.createElement("label"), { className: "bring" });
    const input = Object.assign(document.createElement("input"), { type: "file", accept: "image/jpeg,image/png,image/webp", className: "unseen" });
    tile.append(input, document.createTextNode("From your device"));
    input.addEventListener("change", () => { const [file] = input.files; input.value = ""; if (file && open) bring(file, tile); });
    return tile;
  };
  let forewarned = false;
  const cancelPhoto = () => { coming = null; close(); };
  $("picture-cancel").addEventListener("click", cancelPhoto);
  $("replace").addEventListener("click", async () => {
    tray.hidden = !tray.hidden;
    if (tray.hidden) return;
    tray.textContent = "Loading...";
    const target = open, found = await wait(fetch(picture.dataset.photos).then(r => r.ok ? r.json() : null).catch(() => null));
    if (open !== target) return;
    if (!found) { tray.textContent = "We can’t show your photos right now. Check your connection, then press Replace again."; return; }
    const { photos, admitted, room, full, premium } = found;
    if (!forewarned && (!room || premium)) {      // told before a photo is sent
      forewarned = true;
      refused(room ? `A new photo would make ${admitted + 1}. That is more than Standard holds, so the next time we arrange your pages we will ask you to choose Premium or fewer photos.` : `${full} You can still choose one of the photos already in it.`);
    }
    tray.replaceChildren(...(room ? [elsewhere()] : []), ...photos.filter(p => p.id !== open.asset).map(p => {
      const button = Object.assign(document.createElement("button"), { type: "button", title: p.used ? `${p.name}: change places` : p.name });
      button.append(Object.assign(document.createElement("img"), { src: p.thumb, alt: p.name, loading: "lazy" }));
      if (p.used) button.append(Object.assign(document.createElement("span"), { textContent: "in use" }));
      button.addEventListener("click", async () => { if (await sendPhoto({ asset: p.id }) && open && find(open)) openPhoto(find(open)); });
      return button;
    }));
    if (!tray.children.length) tray.textContent = "There are no other photos.";
  });

  const keep = () => open.kind === "words" ? queue(saveWords) : savePhoto();
  // A click beside the panel puts it away and keeps what was changed. Text selected with the mouse may end out there: the
  // press counts, not only where it is let go. The buttons at the top that lead elsewhere do their own work.
  const INSIDE = ".editor, .frame, dialog, .bar form, .bar a, .spreads, .toasts";
  let pressed = null;
  document.addEventListener("pointerdown", e => { pressed = e.target.closest(INSIDE); }, true);
  async function leave(event) {
    if (!open || pressed || event.target.closest(INSIDE) || !event.target.isConnected) return;
    const target = open;
    if (changed() && !await keep()) return;  // not saved, or it does not fit: the panel stays and says so
    if (open === target) close();
  }

  // Both parts of a photograph across the fold light up together, and so does its one corner icon
  for (const name of ["pointerover", "pointerout"]) document.addEventListener(name, e => {
    const spot = e.target.closest?.(".spot.photo");
    if (!spot || spot.contains(e.relatedTarget)) return;
    spot.closest(".unit").querySelectorAll(`.spot.photo[data-slot="${CSS.escape(spot.dataset.slot)}"]`)
      .forEach(part => part.classList.toggle("lit", name === "pointerover"));
  });
  document.addEventListener("click", async event => {
    const found = event.target.closest(".spot");
    if (!found) return leave(event);
    const next = { kind: found.classList.contains("words") ? "words" : "photo", unit: found.closest(".unit").id, slot: found.dataset.slot };
    if (changed()) {                        // keep what was being changed before going on
      const ok = await keep();
      if (!ok && changed()) return;
    }
    const spot = find(next);
    if (spot) (next.kind === "words" ? openWords : openPhoto)(spot);
  });
  // Cover: its own panel beside the pages, made as that one is: its colours and its layout, each choice a small picture of
  // this cover with its radio button, and its bar code. On a phone it slides in instead of the pages. Undo brings back
  // what was there. Edit > Write the cover writes its lines from the photos and the customer's answers.
  const cover = $("cover-panel"), coverOpen = $("cover-open");
  const coverOn = () => cover.classList.contains("unfolded");
  const showCover = on => {         // on a phone it slides: shown first, then moved in; moved out, then hidden
    if (on) { cover.hidden = false; void cover.offsetWidth; }
    cover.classList.toggle("unfolded", on);
    coverOpen.setAttribute("aria-expanded", on);
    if (!on) setTimeout(() => { if (!coverOn()) cover.hidden = true; }, matchMedia("(max-width: 1000px)").matches ? 250 : 0);
  };
  if (cover) {
    coverOpen.addEventListener("click", async () => {
      const on = !coverOn();
      if (on) { await turnTo(0); if (matchMedia("(max-width: 1000px)").matches) spreads.fold(); }   // the cover first; on a phone, one panel at a time
      showCover(on);
    });
    cover.querySelector(".shut").addEventListener("click", () => { showCover(false); coverOpen.focus(); });
    document.addEventListener("keydown", e => { if (e.key === "Escape" && coverOn()) showCover(false); });
    $("spreads-open")?.addEventListener("click", () => { if (matchMedia("(max-width: 1000px)").matches) showCover(false); }, true);
  }
  const renew = () => cover?.querySelectorAll(".choice img").forEach(img => {     // this cover changed: its small pictures too
    const to = new URL(img.src);
    to.searchParams.set("v", Date.now());
    img.src = to;
  });
  const choose = (list, name, address) => list?.addEventListener("change", async e => {
    const input = e.target.closest(`input[name="${name}"]`);
    if (!input) return;
    const before = list.querySelector(`input[name="${name}"][data-was]`) ?? [...list.querySelectorAll(`input[name="${name}"]`)].find(i => i.defaultChecked);
    const undo = () => { if (before) before.checked = true; };
    if (changed() && !await keep()) { undo(); return; }
    close();
    const reply = await wait(post(address, { [name]: input.value }));
    if (!reply.ok) { undo(); refused(reply.error); return; }
    list.querySelectorAll("input").forEach(i => { i.defaultChecked = i === input; });
    redraw(reply.text);
    renew();
  });
  // Cover colours or Cover layout: one of the two, chosen at the top, shows its pictures beneath, never both
  document.querySelectorAll("#cover-panel [name=cover-view]").forEach(view => view.addEventListener("change", () => {
    document.querySelectorAll("#cover-panel [name=cover-view]").forEach(v => { if ($(v.value)) $(v.value).hidden = !v.checked; });
  }));
  choose($("colour-list"), "colours", $("colour-list")?.dataset.colours);
  choose($("arrangement-list"), "arrangement", $("arrangement-list")?.dataset.arrangement);
  const lines = $("cover-lines");
  lines?.addEventListener("click", async () => {
    if (changed() && !await keep()) return;
    close();
    const reply = await wait(post(lines.dataset.lines, {}));
    if (!reply.ok) { refused(reply.error); return; }
    redraw(reply.text);
    renew();
    if (reply.note) refused(reply.note);
    if (!reply.note || reply.note.includes("a few")) lines.textContent = "Rewrite the cover lines";
  });
  const barcodeOn = $("barcode-on");
  barcodeOn?.addEventListener("change", async () => {
    if (changed() && !await keep()) { barcodeOn.checked = !barcodeOn.checked; return; }
    close();
    const reply = await wait(post(barcodeOn.dataset.barcode, { on: barcodeOn.checked ? "1" : "" }));
    if (reply.ok) { redraw(reply.text); renew(); }
    else { barcodeOn.checked = !barcodeOn.checked; refused(reply.error); }
  });
  // More layouts: the open spread in the look's other pages, each a small picture of it so laid out, as the cover's panel. The
  // words that fit stay, ours too long are shortened, those of a place it lacks are kept for a layout that has it again, and
  // the places the new page gains are written for its photos in the same request: "Changing the layout..." holds the page until
  // all of it is there, so nothing half made is seen. The choice stays when the magazine is made again; Undo brings the earlier page back.
  const layout = $("layout-panel"), layoutOpen = $("layout-open");
  if (layout) {
    const list = $("layout-list"), where = $("layout-where");
    const on = () => layout.classList.contains("unfolded");
    let showing = "";
    const unitNow = () => [...pages.querySelectorAll(".sheet.shown")].map(s => s.closest(".unit")).find(u => u?.dataset.layouts);
    const fill = async () => {
      const unit = unitNow(), sign = unit ? unit.id + unit.querySelector("img")?.getAttribute("src") : "";
      if (sign === showing) return;
      showing = sign;
      if (!unit) { where.textContent = "These pages keep their layout. Turn to another spread to change its layout."; list.replaceChildren(); return; }
      let reply = null;
      try {
        const answer = await fetch(unit.dataset.layouts, { headers: { Accept: "application/json" } });
        if (answer.ok) reply = await answer.json();
      } catch { /* no connection */ }
      if (showing !== sign) return;
      if (!reply) {                                 // asked again when the panel is opened or the page turned
        showing = ""; list.replaceChildren();
        where.textContent = "We can’t show the other layouts right now. Check your connection, then open this again.";
        return;
      }
      where.textContent = reply.label;
      list.dataset.address = reply.address; list.dataset.unit = unit.id;
      list.replaceChildren(...reply.choices.map(c => {
        const label = document.createElement("label"), img = new Image(), input = document.createElement("input"), name = document.createElement("span");
        label.className = "choice";
        Object.assign(img, { src: c.img, alt: "", width: 200, height: 141, loading: "lazy" });
        Object.assign(input, { type: "radio", name: "layout", value: c.value, checked: c.on, defaultChecked: c.on });
        name.textContent = c.name;
        label.append(img, input, name);
        return label;
      }));
    };
    const show = yes => {
      if (yes) { layout.hidden = false; void layout.offsetWidth; }
      layout.classList.toggle("unfolded", yes);
      layoutOpen.setAttribute("aria-expanded", yes);
      if (yes) fill();
      if (!yes) setTimeout(() => { if (!on()) layout.hidden = true; }, matchMedia("(max-width: 1000px)").matches ? 250 : 0);
    };
    layoutOpen.addEventListener("click", () => {
      const yes = !on();
      if (yes && cover && coverOn()) showCover(false);                 // one panel beside the pages at a time
      if (yes && matchMedia("(max-width: 1000px)").matches) spreads.fold();
      show(yes);
    });
    coverOpen?.addEventListener("click", () => { if (on()) show(false); });
    layout.querySelector(".shut").addEventListener("click", () => { show(false); layoutOpen.focus(); });
    document.addEventListener("keydown", e => { if (e.key === "Escape" && on()) show(false); });
    // More layouts is grey while the pages in view have no other layout, and its panel closes when the owner turns to them.
    // Turning to a spread that has others, a few fine gold sparks rise around its name and fade (on a phone too, when motion is welcome)
    let sparkled = "";
    const sparkle = () => {
      if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;      // on a phone too, around "More"
      const half = layoutOpen.offsetWidth / 2;
      layoutOpen.querySelectorAll(".spark").forEach(s => s.remove());
      layoutOpen.classList.remove("sparkling"); void layoutOpen.offsetWidth; layoutOpen.classList.add("sparkling");
      for (let i = 0; i < 14; i++) {
        const spark = document.createElement("i"), turn = (i / 14) * Math.PI * 2 + Math.random() * .4;
        spark.className = "spark";
        spark.setAttribute("aria-hidden", "true");
        spark.style.setProperty("--x", `${Math.cos(turn) * (half + 6 + Math.random() * 26)}px`);
        spark.style.setProperty("--y", `${Math.sin(turn) * (18 + Math.random() * 14)}px`);
        spark.style.setProperty("--d", `${Math.random() * 200}ms`);
        spark.style.setProperty("--s", (0.7 + Math.random() * 0.8).toFixed(2));
        spark.addEventListener("animationend", () => spark.remove());
        layoutOpen.append(spark);
      }
    };
    const sync = () => {
      const unit = unitNow(), has = Boolean(unit);
      layoutOpen.disabled = !has;
      if (has && unit.id !== sparkled && !on()) sparkle();
      sparkled = unit ? unit.id : "";
      if (!has && on()) show(false);
      else if (on()) fill();
    };
    new MutationObserver(sync).observe(pages, { attributes: true, attributeFilter: ["class", "src"], subtree: true, childList: true });
    sync();
    list.addEventListener("change", async e => {
      const input = e.target.closest('input[name="layout"]');
      if (!input) return;
      const before = [...list.querySelectorAll("input")].find(i => i.defaultChecked);
      const undo = () => { if (before) before.checked = true; };
      if (changed() && !await keep()) { undo(); return; }
      close();
      // shown only once it is whole: the new layout and the words of its new places, written in the same request
      const reply = await hold(queue(async () => {
        const answer = await post(list.dataset.address, { layout: input.value });
        if (answer.ok) await redraw(answer.text);           // the new pages are drawn and in their place before the spinner goes
        return answer;
      }), "Changing the layout...");
      if (!reply?.ok) { undo(); refused(reply?.error || "Something went wrong. Please try again."); return; }
      list.querySelectorAll("input").forEach(i => { i.defaultChecked = i === input; });
      if (reply.note) refused(reply.note);
    });
  }
  // --- the chat of a spread: the only place, besides the words under the photos, where the owner tells us facts. Optional:
  // a discreet button, a reminder in the list of things to check. What is told is kept and answered by our code; only
  // Write it with this asks us to write the spread again, a few times at most, and Undo brings the earlier words back.
  const told = $("told-panel"), toldOpen = $("told-open");
  if (told) {
    const body = $("told-body");
    const on = () => told.classList.contains("unfolded");
    const shownUnit = () => [...pages.querySelectorAll(".sheet.shown")].map(s => s.closest(".unit")).find(u => u?.dataset.chat);
    let unitId = "", drawn = "";                 // the spread in view, and the one whose chat is shown
    const drafts = new Map();                    // what was typed and not sent, for each spread: turning the page does not lose it
    const title = told.querySelector("header b");
    const grow = box => {
      const log = body.querySelector(".told-log"), last = log && log.scrollHeight - log.scrollTop - log.clientHeight < 24;
      box.style.height = "auto";
      box.style.height = `${box.scrollHeight + 2}px`;
      box.style.overflowY = box.scrollHeight > box.clientHeight + 2 ? "auto" : "hidden";        // past its most (editor.css)
      if (last) log.scrollTop = log.scrollHeight;            // the box takes its room from what was told: the last of it stays in sight
    };
    // The keyboard of a phone covers the foot of the page without the page knowing: what is left in sight is the visual
    // viewport. While it is up the panel stands on it, no higher than what is left (editor.css, .typing).
    const view = window.visualViewport, KEYS = 120;         // px: less than this is the browser's own bar coming and going
    const fit = () => {
      const whole = document.documentElement.clientHeight, keys = view ? whole - view.height - view.offsetTop : 0;
      const up = on() && matchMedia("(max-width: 1000px)").matches && view.scale < 1.05 && whole - view.height > KEYS && body.contains(document.activeElement);
      const log = body.querySelector(".told-log"), box = body.querySelector(".told-form textarea");
      const last = log && log.scrollHeight - log.scrollTop - log.clientHeight < 24;
      told.classList.toggle("typing", up);
      told.classList.toggle("tight", up && view.height < 270);           // a phone on its side
      if (up) { told.style.setProperty("--keys", `${Math.max(keys, 0)}px`); told.style.setProperty("--seen", `${view.height}px`); }
      if (box) grow(box);
      if (last) log.scrollTop = log.scrollHeight;            // the last thing told stays in sight as the room shrinks
    };
    for (const name of ["resize", "scroll"]) view?.addEventListener(name, fit);
    body.addEventListener("focusin", fit);
    const draw = html => {
      body.innerHTML = html;
      drawn = unitId;
      const box = body.querySelector(".told-form textarea");
      if (box && drafts.get(drawn)) { box.value = drafts.get(drawn); grow(box); }
      title.textContent = body.querySelector(".told-where")?.textContent || "Tell us about these pages";
      const log = body.querySelector(".told-log");
      log.scrollTop = log.scrollHeight;
    };
    const fill = async (force) => {
      const unit = $(unitId) || shownUnit();
      if (!unit) { unitId = ""; title.textContent = "Tell us about these pages"; body.innerHTML = '<p class="told-hint">These pages are ours. Turn to another spread to tell us about it.</p>'; return; }
      if (!force && unit.id === body.dataset.unit) return;
      unitId = unit.id; body.dataset.unit = unit.id;
      let text = "";
      try {
        const reply = await fetch(unit.dataset.chat, { headers: { Accept: "text/html" } });
        if (reply.ok) text = await reply.text();
      } catch { /* no connection */ }
      if (unitId !== unit.id) return;                       // turned further meanwhile
      if (text) { draw(text); return; }
      delete body.dataset.unit; drawn = "";                 // never the words of another spread under these pages
      title.textContent = "Tell us about these pages";
      body.innerHTML = '<p class="told-hint">We can’t open this right now. Check your connection, then turn the page or open it again.</p>';
    };
    const show = yes => {
      if (yes) { told.hidden = false; void told.offsetWidth; }
      told.classList.toggle("unfolded", yes);
      toldOpen.setAttribute("aria-expanded", yes);
      if (!yes) setTimeout(() => { if (!on()) told.hidden = true; }, matchMedia("(max-width: 1000px)").matches ? 250 : 0);
    };
    const openFor = async id => {
      const unit = $(id);
      if (!unit) return;
      const at = sheets().indexOf(unit.querySelector(".sheet"));
      if (at >= 0 && !unit.querySelector(".sheet.shown")) flip.show(flip.wide ? Math.floor((at + 1) / 2) : at);
      if (cover && coverOn()) showCover(false);
      layout?.classList.contains("unfolded") && $("layout-open")?.click();
      if (matchMedia("(max-width: 1000px)").matches) spreads.fold();
      unitId = id;
      show(true);
      await fill(true);
      body.querySelector("textarea")?.focus({ preventScroll: true });
    };
    toldOpen.addEventListener("click", () => {
      if (on()) { show(false); return; }
      const unit = shownUnit();
      if (unit) openFor(unit.id); else { unitId = ""; show(true); fill(true); }
    });
    told.querySelector(".shut").addEventListener("click", () => { show(false); toldOpen.focus(); });
    document.addEventListener("keydown", e => { if (e.key === "Escape" && on()) show(false); });
    coverOpen?.addEventListener("click", () => { if (on()) show(false); });
    $("layout-open")?.addEventListener("click", () => { if (on()) show(false); });
    document.addEventListener("tell", e => openFor(e.detail));
    // turning the page: the chat follows the spread in view; the button is grey where there is none, and carries a dot
    // while the spread in view was written from its photos alone
    const sync = () => {
      const unit = shownUnit();
      toldOpen.disabled = !unit;
      toldOpen.classList.toggle("invite", !!unit && unit.dataset.written !== undefined && !unit.dataset.heard);
      if (on() && unit && unit.id !== unitId) { unitId = unit.id; fill(true); }
      else if (on() && !unit && unitId) { unitId = ""; fill(true); }
    };
    new MutationObserver(sync).observe(pages, { attributes: true, attributeFilter: ["class", "data-heard"], subtree: true, childList: true });
    sync();
    body.addEventListener("submit", async e => {
      e.preventDefault();
      const form = e.target, text = form.querySelector("textarea").value.trim();
      if (!text) return;
      const from = drawn;
      form.querySelector(".send").disabled = true;
      const reply = await post(form.dataset.address, { text });
      form.querySelector(".send").disabled = false;
      if (!reply.ok) { refused(reply.error); return; }
      if (drafts.get(from)?.trim() === text) drafts.delete(from);
      answered(from, reply.text);
    });
    body.addEventListener("keydown", e => {
      if (e.key === "Enter" && !e.shiftKey && e.target.matches(".told-form textarea")) { e.preventDefault(); e.target.form.requestSubmit(); }
    });
    // the box is one line and grows as the words reach its end, up to a few lines, then it scrolls
    body.addEventListener("input", e => {
      const box = e.target.closest(".told-form textarea");
      if (!box) return;
      drafts.set(drawn, box.value);
      grow(box);
    });
    // The answer to what was sent from a spread's chat: shown if it is still the one in view, and its marks (something was
    // told, something may no longer match) kept on its pages, which are not drawn again
    const answered = (from, html) => {
      if (from === unitId) draw(html);
      const unit = $(from), page = new DOMParser().parseFromString(html, "text/html");
      if (!unit) return;
      for (const [mark, found] of [["heard", ".said:not(.whole)"], ["stale", ".said.stale"]]) {
        const n = page.querySelectorAll(found).length;
        if (n) unit.dataset[mark] = n; else delete unit.dataset[mark];
      }
    };
    const write = async () => {
      const button = body.querySelector(".told-write");
      if (!button || button.disabled) return;
      if (changed() && !await keep()) return;
      close();
      const reply = await hold(queue(async () => {
        const answer = await post(button.dataset.address, {});
        if (answer.ok) await redraw(answer.text);
        return answer;
      }), "Writing these pages with what you told us...");
      if (!reply?.ok) { refused(reply?.error || "Something went wrong. Please try again."); return; }
      if (reply.note) refused(reply.note);
      fill(true);
    };
    body.addEventListener("click", async e => {
      const kept = e.target.closest("[data-keep]");
      if (kept) {                                   // it still holds for the photos now here
        const from = drawn, reply = await post(body.querySelector(".told-form").dataset.address, { keep: kept.dataset.keep });
        if (reply.ok) answered(from, reply.text); else refused(reply.error);
        return;
      }
      const gone = e.target.closest("[data-forget]");
      if (gone) {
        const from = drawn, reply = await post(body.querySelector(".told-form").dataset.address, { forget: gone.dataset.forget });
        if (reply.ok) answered(from, reply.text); else refused(reply.error);
        return;
      }
      if (e.target.closest(".told-write")) write();
    });
    document.addEventListener("tell-write", async e => { await openFor(e.detail); write(); });
  }
  $("cancel").addEventListener("click", close);
  document.addEventListener("keydown", e => {
    if (!open) return;
    if (e.key === "Escape") cancelPhoto();
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) (open.kind === "words" ? words : picture).requestSubmit();
  });
  window.addEventListener("beforeunload", e => { if (changed()) e.preventDefault(); });
}

const ready = document.querySelector("[data-download]");
if (ready && !sessionStorage.getItem(ready.href)) {
  sessionStorage.setItem(ready.href, "1");   // once, not again on every reload
  ready.click();
}

// Once, on a new magazine: where its cover's colours are changed. Gone when closed, when Cover is opened, or after a while.
(() => {
  const hint = document.getElementById("cover-hint");
  if (!hint) return;
  try { if (localStorage.getItem(hint.dataset.key)) return; localStorage.setItem(hint.dataset.key, "1"); } catch { return; }
  const away = () => hint.remove();
  hint.hidden = false;
  const box = hint.getBoundingClientRect(), room = 10;      // centred under Cover, moved only as far as the screen needs
  const shift = Math.min(0, innerWidth - room - box.right) || Math.max(0, room - box.left);
  hint.style.setProperty("--shift", `${shift}px`);
  hint.querySelector("button").addEventListener("click", away);
  document.getElementById("cover-open")?.addEventListener("click", away);
  setTimeout(away, 12000);
})();

// The Edit list opens beneath its button and is moved left only as far as the window needs, so on a narrow phone it never
// runs past the edge (even folded, it would widen the page)
const editList = $("edit-list");
if (editList) {
  const fit = () => {
    editList.style.left = "";
    const over = editList.getBoundingClientRect().right - (document.documentElement.clientWidth - 12);    // the screen, not the page it widens
    if (over > 0) editList.style.left = `${parseFloat(getComputedStyle(editList).left) - over}px`;
  };
  addEventListener("resize", fit);
  editList.parentElement.querySelector(".unroll").addEventListener("click", fit);     // measured again once the fonts are in
  fit();
}
