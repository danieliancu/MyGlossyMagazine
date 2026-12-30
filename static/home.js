import "./look.js";
import "./mine.js";

// --- the carousel: three covers (Wedding, Birthday, New Baby), one in the middle, the next smaller at its right, cut where the
// page ends; one arrow, at the right, and round again. At rest every cover shows itself as it comes; the one in the middle
// turns through its photographs, round and round, each new name typed over its title, from the first when it comes there,
// so that it arrives as it was seen at the side. At its left the photographs it turns through, the one it shows
// framed in red.
const deck = JSON.parse(document.getElementById("deck").textContent);          // [design, look, name, example pages, turns, soon]
const stage = document.querySelector(".stage");
const places = [...stage.querySelectorAll(".deck .cover")];      // five, at -2 … 2; only the middle and the next are seen
const reel = stage.querySelector(".strip .reel");
const frames = () => [...reel.children].slice(0, 3);             // the three photographs of the cover in the middle
const still = matchMedia("(prefers-reduced-motion: reduce)");
const covers = deck;
let now = 0, settled = false;
const nth = i => covers[((i % covers.length) + covers.length) % covers.length];
const SHOWN = 3000, TYPED = 110;                 // SHOWN: how long a cover stays before the next photo

function dress(place, cover) {                                   // a place shows this cover, as it comes
  const [design, slug, name, pages, turns, soon] = cover;
  place.querySelectorAll(".swap").forEach(layer => layer.remove());
  place._cover = cover;
  place.querySelector("img").src = turns.length ? turns[0].image : `${stage.dataset.covers}${design}/${slug}.webp`;
  Object.assign(place.dataset, { look: design, name, slug });
  if (soon) place.dataset.soon = ""; else delete place.dataset.soon;
  if (pages) place.dataset.pages = pages; else delete place.dataset.pages;
  place.setAttribute("aria-label", `Look inside ${name}`);
}
function framed(i) { frames().forEach((frame, k) => frame.classList.toggle("on", k === i)); }     // the photograph on the cover
function frame(turn, k) {                                        // a photograph of the strip: a button that puts it on the cover
  return Object.assign(document.createElement("span"), { className: k ? "" : "on", role: "button", tabIndex: 0,
    ariaLabel: `Show photo ${k + 1}`, innerHTML: `<img alt="" src="${turn.photo}">` });
}
// The strip as a film: the next cover's three photographs come up from beneath, the first framed, the others go up and out.
const ROLL = 700;
let rolled = false, unroll = null;                               // rolled: the strip shows already the cover coming next
function roll(turns) {
  unroll?.();
  const fresh = turns.slice(0, 3).map((turn, k) => frame(turn, k));
  const old = [...reel.children], done = () => { unroll = null; old.forEach(o => o.remove()); reel.style.transition = reel.style.transform = ""; };
  reel.append(...fresh);
  if (still.matches || !reel.offsetParent) { done(); return; }   // not seen, or no movement wished: at once
  const by = fresh[0].offsetTop - old[0].offsetTop;
  reel.style.transition = `transform ${ROLL}ms cubic-bezier(.45, 0, .2, 1)`;
  reel.style.transform = `translateY(${-by}px)`;
  const timer = setTimeout(done, ROLL + 30);
  unroll = () => { clearTimeout(timer); done(); };
}
function settle() {                                              // who stands where, and who may be clicked
  for (const place of places) {
    const at = +place.dataset.at;
    place.tabIndex = at === 0 || at === 1 ? 0 : -1;
    place.setAttribute("aria-hidden", !(at === 0 || at === 1));
    place.classList.toggle("now", at === 0);
  }
  if (rolled) rolled = false;                                   // the film has come on already, before the cover
  else if (settled) roll(nth(now)[4]);                           // the arrow: the film comes on with the cover
  settled = true;
  stage.setAttribute("aria-label", `Templates: ${nth(now)[2]}, ${(now % covers.length + covers.length) % covers.length + 1} of ${covers.length}`);
  document.getElementById("stage-below").textContent = `${nth(now)[2]} Magazine · ${nth(now)[5] ? "Coming soon" : "Example cover"}`;     // under it, the name of the cover in the middle
  turnsOf();
}
function fill() {                                                // every place from the cover now in the middle
  for (const place of places) dress(place, nth(now + +place.dataset.at));
  settle();
}
function step(way) {
  stopTurns();
  const left = places.find(p => p.dataset.at === "0");
  if (left) setTimeout(() => { if (left.dataset.at !== "0") dress(left, left._cover); }, 1000);     // once it has faded away, it is as it comes again
  now += way;
  for (const place of places) {
    let at = +place.dataset.at - way;
    if (Math.abs(at) > 2) {                                      // the one that left comes back on the other side, unseen
      at = -Math.sign(at) * 2;
      place.classList.add("jump");
      dress(place, nth(now + at));
    }
    place.dataset.at = at;
  }
  requestAnimationFrame(() => places.forEach(p => p.classList.remove("jump")));
  settle();
}
stage.addEventListener("click", e => {
  const arrow = e.target.closest("[data-slide]"), place = e.target.closest(".cover");
  if (arrow) { step(+arrow.dataset.slide); return; }
  if (place && place.dataset.at !== "0") {                       // the next comes to the middle; the middle one opens (look.js)
    e.preventDefault(); e.stopImmediatePropagation();
    step(Math.sign(+place.dataset.at));
  }
}, true);
stage.addEventListener("keydown", e => {
  if (e.key === "ArrowRight" && !e.target.closest("dialog")) { e.preventDefault(); step(1); }
});

// The photographs of the cover in the middle, one after another, then the next cover comes to the middle: the photograph fades out and the next in
// under its words and the name, which stay as they are; then the name is taken back letter by letter and the next typed in
// its place (each letter's end as a share of the cover's width), the caret in the colour of the name. Every change is seen
// whole, with its fades: while the page is not looked at it waits, and goes on when it is looked at again.
const FADE = 1300, ERASED = 70, PAUSE = 300, FRAMED = 600;
let timers = [], run = 0, held = 0, paused = false;     // held: the photograph now on the cover in the middle
const later = (ms, fn) => timers.push(setTimeout(fn, ms));
const lasts = (from, to) => FADE + from.edges.length * ERASED + PAUSE + to.edges.length * TYPED + 6 * TYPED;
const middle = () => places.find(p => p.dataset.at === "0");
function stopTurns() { timers.forEach(clearTimeout); timers = []; run += 1; paused = false; }
// Nothing turns before every picture of every cover is loaded: till then the first cover stands still, as it comes.
// They are fetched once the page itself is loaded, so the first cover is never kept waiting by them.
const ready = new Promise(done => document.readyState === "complete" ? done() : addEventListener("load", done, { once: true }))
  .then(() => matchMedia("(min-width: 801px)").matches || new Promise(() => {}))     // a phone shows no stage: it fetches nothing
  .then(() => Promise.all(covers.flatMap(cover => cover[4]).flatMap(turn => [turn.image, turn.photo, turn.words, turn.named])
    .filter(Boolean).map(src => { const img = new Image(); img.src = src; return img.decode().catch(() => {}); })));
function turnsOf() {                                             // the cover has just come to the middle, as it comes
  stopTurns();
  held = 0;
  const mine = run;
  if (!still.matches) ready.then(() => { if (run === mine) later(SHOWN, turnOn); });
}
function go(to) {                                                // photograph `to` on the cover in the middle; how long it takes
  const place = middle(), turns = place._cover?.[4] || [], from = held;
  if (to === from || !turns[to]) return 0;
  held = to;
  framed(to);                                                    // first it lights up at the left,
  later(FRAMED, () => show(place, turns[from], turns[to]));      // then the cover changes to it
  return FRAMED + lasts(turns[from], turns[to]) + 40;
}
function turnOn() {
  if (document.hidden || held_by) { paused = true; return; }     // not now: when the page is looked at again, the pointer gone
  const turns = middle()?._cover?.[4] || [], next = held + 1;
  if (next >= turns.length) {                                    // its photographs all seen: the film comes on, then the next cover
    roll(nth(now + 1)[4]); rolled = true;
    later(ROLL + 150, () => step(1));
    return;
  }
  later(go(next), () => later(SHOWN, turnOn));
}
function resume(ms) { if (paused && !document.hidden && !held_by) { paused = false; later(ms, turnOn); } }
document.addEventListener("visibilitychange", () => resume(1200));
// The owner may take over: a photograph of the strip clicked (or Enter on it) goes on the cover at once, and the turning
// waits IDLE before going on; while the pointer (or the keyboard) is on the cover or the strip, nothing turns.
const IDLE = 10000;
let held_by = 0;                                                 // how many of the cover and the strip the pointer or focus is on
function pick(k) {
  if (k < 0) return;
  if (rolled) step(1);                                           // the film shows the next cover already: it comes first
  stopTurns();
  const took = go(k);
  later(took + IDLE, turnOn);
}
reel.addEventListener("click", e => pick(frames().indexOf(e.target.closest("span"))));
reel.addEventListener("keydown", e => {
  if (e.key !== "Enter" && e.key !== " ") return;
  e.preventDefault(); pick(frames().indexOf(e.target.closest("span")));
});
for (const area of [reel.parentElement, ...places]) {
  const on = () => { if (!area._in && (area === reel.parentElement || area.dataset.at === "0")) { area._in = true; held_by += 1; } };
  const off = e => {
    if (!area._in || (e.type === "focusout" && area.contains(e.relatedTarget))) return;
    area._in = false; held_by -= 1; resume(1500);
  };
  area.addEventListener("mouseenter", on); area.addEventListener("mouseleave", off);
  area.addEventListener("focusin", on); area.addEventListener("focusout", off);
}
function show(place, from, to) {
  const sheet = place.querySelector(".sleeve"), before = [...sheet.querySelectorAll(".swap")], mine = run;
  const layer = document.createElement("span");
  layer.className = "swap";
  layer.innerHTML = `<img class="was" alt="" src="${from.photo}"><img class="next" alt="" src="${to.photo}"><img alt="" src="${to.words}"><img class="named" alt="" src="${from.named}"><img class="named" alt="" src="${to.named}"><i class="caret"></i>`;
  const [, , , old, named] = layer.querySelectorAll("img"), caret = layer.querySelector(".caret");
  if (to.caret) caret.style.background = to.caret;
  const band = turn => { caret.style.top = `${turn.band[0]}%`; caret.style.height = `${turn.band[1] - turn.band[0]}%`; };
  const at = (img, share) => { img.style.clipPath = `inset(0 ${100 - share}% 0 0)`; caret.style.left = `${share}%`; };
  const n = from.edges.length, typing = FADE + n * ERASED + PAUSE;
  const steps = [
    [60, () => layer.classList.add("out")],                      // the photograph goes, the name stays
    [650, () => layer.classList.add("in")],                      // and the next comes
    [FADE, () => { before.forEach(b => b.remove()); layer.classList.add("typing"); }],
    ...from.edges.map((_, k) => [FADE + (k + 1) * ERASED, () => at(old, k < n - 1 ? from.edges[n - 2 - k] : from.start)]),
    [typing, () => { band(to); at(named, to.start); }],
    ...to.edges.map((share, k) => [typing + (k + 1) * TYPED, () => at(named, share)]),
    [typing + to.edges.length * TYPED + 6 * TYPED, () => { layer.classList.remove("typing"); sheet.querySelector("img").src = to.image; }],   // the cover opened is the one shown
  ];
  Promise.all([...layer.querySelectorAll("img")].map(i => i.decode().catch(() => {}))).then(() => {
    if (mine !== run) return;                                    // the cover has moved on meanwhile
    band(from); at(named, to.start); at(old, 100); caret.style.left = `${from.edges.at(-1)}%`; sheet.append(layer);
    requestAnimationFrame(() => requestAnimationFrame(() => steps.forEach(([t, f]) => later(t, f))));     // every step from its start, the fades seen
  });
}
fill();

// --- the wide photo rises more slowly than the page; it is half as high again as its place, so no edge shows
const wide = document.querySelector(".landscape"), photos = wide.querySelector(".photos");
let waiting = false;
function drift() {
  waiting = false;
  const box = wide.getBoundingClientRect(), way = (innerHeight + box.height) / 2;
  const place = Math.min(Math.max((box.top + box.height / 2 - innerHeight / 2) / way, -1), 1);   // 1 enters below, -1 has left above
  photos.style.transform = still.matches ? "" : `translateY(${-place * box.height / 4}px)`;
}
const ask = () => { if (!waiting) { waiting = true; requestAnimationFrame(drift); } };
addEventListener("scroll", ask, { passive: true });
addEventListener("resize", ask);
drift();

// --- the wide photos and their titles take turns
const turns = [[...photos.querySelectorAll("img")], [...wide.querySelector(".stories").children]];
let shown = 0;
setInterval(() => {
  if (document.hidden || still.matches) return;
  shown = (shown + 1) % turns[0].length;
  turns.forEach(group => group.forEach((one, i) => one.classList.toggle("on", i === shown)));
}, 4000);

// --- on a phone the covers are a carousel: one in the middle, its neighbours at the sides, and no end. The button under it
// makes the one in the middle. It turns by itself until it is touched, and again when another group is chosen.
const every = document.querySelector(".every"), make = document.querySelector(".begin.this"), phone = matchMedia("(max-width: 800px)");
const tracks = [...every.querySelectorAll(".track")], SPARE = 4;
const inView = () => tracks.find(track => track.clientWidth);
const stepOf = track => track.children[SPARE + 1].offsetLeft - track.children[SPARE].offsetLeft;
const placeOf = track => Math.min(Math.max(Math.round(track.scrollLeft / stepOf(track)), 0), track.children.length - 1);
const goTo = (track, place, behavior) => track.scrollTo({ left: place * stepOf(track), behavior });
let touching = false, touched = false, resting, turning;

for (const track of tracks) {
  // The last covers stand once more before the first and the first after the last; only a phone shows these copies.
  const own = [...track.children], copy = (li, nth) => {
    const twin = li.cloneNode(true);
    twin.className = "twin"; twin.dataset.nth = nth; twin.setAttribute("aria-hidden", "true");
    twin.querySelector("a").tabIndex = -1;
    return twin;
  };
  own.forEach((li, nth) => { li.dataset.nth = nth; });
  track.prepend(...own.slice(-SPARE).map((li, i) => copy(li, own.length - SPARE + i)));
  track.append(...own.slice(0, SPARE).map(copy));
  track.dataset.now = 0;
  track.classList.add("round");
  new ResizeObserver(() => stand(track)).observe(track);     // also when a hidden row is shown
}
/** Puts the cover that was in the middle there again, without moving: its own place, not that of a copy. */
function stand(track) {
  if (phone.matches && track.clientWidth) { goTo(track, SPARE + +track.dataset.now, "instant"); follow(); }
}
function follow() {
  const track = inView();
  if (!phone.matches || !track) return;
  const { nth } = track.children[placeOf(track)].dataset;
  track.dataset.now = nth;
  for (const li of track.children) li.classList.toggle("now", li.dataset.nth === nth);       // the copy too, so that changing places is not seen
  const cover = track.querySelector("li.now:not(.twin) a");
  if (make.getAttribute("href") === cover.dataset.make) return;
  make.href = cover.dataset.make;
  make.firstChild.textContent = "soon" in cover.dataset ? "See what’s inside" : "Start this magazine for free";     // one still to come leads to its page
  make.querySelector("span").textContent = `: ${cover.querySelector("b").textContent}`;
}
function rest() {                                            // once it lies still on a copy, it goes on from the cover itself
  clearTimeout(resting);
  resting = setTimeout(() => {
    const track = inView();
    if (phone.matches && track && !touching && track.children[placeOf(track)].classList.contains("twin")) stand(track);
  }, 140);
}
every.addEventListener("scroll", () => { follow(); rest(); }, { passive: true, capture: true });      // of the rows inside it
every.addEventListener("touchstart", () => { touching = true; }, { passive: true });
for (const kind of ["touchend", "touchcancel"]) every.addEventListener(kind, () => { touching = false; rest(); }, { passive: true });
every.addEventListener("click", e => {                       // an arrow or a neighbour moves it on; the cover in the middle opens
  const arrow = e.target.closest(".slide");
  if (arrow && phone.matches) {
    e.stopPropagation();
    const track = inView();
    goTo(track, placeOf(track) + +arrow.dataset.slide, still.matches ? "instant" : "smooth");
    return;
  }
  const li = e.target.closest(".track li"), track = li?.parentElement;
  if (!li || !phone.matches || li.classList.contains("now")) return;
  e.preventDefault(); e.stopPropagation();
  goTo(track, [...track.children].indexOf(li), still.matches ? "instant" : "smooth");
}, true);
for (const place of [every, make]) for (const kind of ["pointerdown", "keydown", "focusin"]) place.addEventListener(kind, e => {
  touched = !e.target.closest(".tabs");
  if (!touched) goOn();
});
function goOn() { clearInterval(turning); turning = setInterval(turn, 4000); }
function turn() {
  const track = inView();
  if (touched || !phone.matches || !track || document.hidden || still.matches || document.querySelector("dialog[open], .menu.unfolded")) return;
  const box = track.getBoundingClientRect();
  if (box.top < 0 || box.bottom > innerHeight) return;       // only while the whole of it is seen
  goTo(track, placeOf(track) + 1, "smooth");
}
goOn();
tracks.forEach(stand);
