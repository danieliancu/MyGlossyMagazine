import "./look.js";
import "./mine.js";

// --- by occasion, theme or style: the carousel shows the covers that belong to it
// One cover in the middle, its neighbours smaller and fading at its sides, cut where the page ends. For now it moves only
// with the arrows (or a neighbour clicked); a cover with other photographs (its "turns") shows them in turn, round and
// round, each new name typed over its title, on a clock of its own: left and come back to, it is where it would have been.
const deck = JSON.parse(document.getElementById("deck").textContent);
const stage = document.querySelector(".stage"), groups = [...document.querySelectorAll("[data-group]")];
const places = [...stage.querySelectorAll(".deck .cover")];      // five, at -2 … 2; the outer two hidden, ready to come in
const still = matchMedia("(prefers-reduced-motion: reduce)");
let covers = deck[groups[0].dataset.group], now = 0;
const nth = i => covers[((i % covers.length) + covers.length) % covers.length];
const SHOWN = 5000, TYPED = 110;

function dress(place, cover) {                                   // a place shows this cover
  const [design, slug, name, pages] = cover;
  place.querySelectorAll(".swap").forEach(layer => layer.remove());
  place._cover = cover;
  const turns = cover[4];                                        // a cover with turns shows the photograph its clock is at
  place.querySelector("img").src = turns.length ? turns[turns.length > 1 && !still.matches ? when(turns).i : 0].image : `${stage.dataset.covers}${design}/${slug}.webp`;
  Object.assign(place.dataset, { look: design, name, slug });
  if (pages) place.dataset.pages = pages; else delete place.dataset.pages;
  place.setAttribute("aria-label", `Look inside ${name}`);
}
function settle() {                                              // who stands where, and who may be clicked
  for (const place of places) {
    const at = +place.dataset.at, middle = at === 0;
    place.tabIndex = Math.abs(at) <= 1 ? 0 : -1;
    place.setAttribute("aria-hidden", Math.abs(at) > 1);
    place.classList.toggle("now", middle);
  }
  const middle = places.find(p => p.dataset.at === "0");
  stage.setAttribute("aria-label", `Templates: ${nth(now)[2]}, ${(now % covers.length + covers.length) % covers.length + 1} of ${covers.length}`);
  turnsOf();
}
function fill() {                                                // every place from the cover now in the middle
  for (const place of places) dress(place, nth(now + +place.dataset.at));
  settle();
}
function step(way) {
  stopTurns();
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
  if (place && place.dataset.at !== "0") {                       // a neighbour comes to the middle; the middle one opens (look.js)
    e.preventDefault(); e.stopImmediatePropagation();
    step(Math.sign(+place.dataset.at));
  }
}, true);
stage.addEventListener("keydown", e => {
  const way = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
  if (way && !e.target.closest("dialog")) { e.preventDefault(); step(way); }
});
document.querySelector(".groups").addEventListener("click", e => {
  const chosen = e.target.closest("[data-group]");
  if (!chosen || chosen.getAttribute("aria-pressed") === "true") return;
  groups.forEach(b => b.setAttribute("aria-pressed", b === chosen));
  stopTurns();
  covers = deck[chosen.dataset.group]; now = 0;
  stage.classList.add("changing");                               // the covers of the group fade in where the others were
  setTimeout(() => { fill(); stage.classList.remove("changing"); }, still.matches ? 0 : 220);
});

// The photographs of a cover, one after another and round again: the photograph fades out and the next in under its words
// and the name, which stay as they are; then the name is taken back letter by letter and the next typed in its place (each
// letter's end as a share of the cover's width). All of it is read off one clock started with the page, so a cover that
// comes back into view (another group, the arrows) takes up the change where it is, even halfway through.
const FADE = 1300, ERASED = 70, PAUSE = 300, START = performance.now();
let timers = [], run = 0;
const later = (ms, fn) => timers.push(setTimeout(fn, ms));
const lasts = (from, to) => FADE + from.edges.length * ERASED + PAUSE + to.edges.length * TYPED + 6 * TYPED;
function when(turns, t = performance.now() - START) {            // the photograph held (or left), how far into its change, how long until what comes next
  const spans = turns.map((turn, i) => [SHOWN, lasts(turn, turns[(i + 1) % turns.length])]);
  let left = t % spans.reduce((sum, [held, change]) => sum + held + change, 0);
  for (const [i, [held, change]] of spans.entries()) {
    if (left < held) return { i, into: null, wait: held - left };
    left -= held;
    if (left < change) return { i, into: left, wait: change - left };
    left -= change;
  }
  return { i: 0, into: null, wait: SHOWN };
}
function stopTurns() { timers.forEach(clearTimeout); timers = []; run += 1; }
function turnsOf() {
  stopTurns();
  if (still.matches) return;
  for (const place of places) {
    const turns = place._cover?.[4] || [];
    if (turns.length < 2) continue;
    const { i, into, wait } = when(turns);
    if (into !== null) show(place, turns[i], turns[(i + 1) % turns.length], into);
    later(wait + 20, turnsOf);
  }
}
function show(place, from, to, into) {
  const sheet = place.querySelector(".sleeve"), before = [...sheet.querySelectorAll(".swap")], mine = run;
  const layer = document.createElement("span");
  layer.className = "swap";
  layer.innerHTML = `<img class="was" alt="" src="${from.photo}"><img class="next" alt="" src="${to.photo}"><img alt="" src="${to.words}"><img class="named" alt="" src="${from.named}"><img class="named" alt="" src="${to.named}"><i class="caret"></i>`;
  const [, , , old, named] = layer.querySelectorAll("img"), caret = layer.querySelector(".caret");
  const band = turn => { caret.style.top = `${turn.band[0]}%`; caret.style.height = `${turn.band[1] - turn.band[0]}%`; };
  const at = (img, share) => { img.style.clipPath = `inset(0 ${100 - share}% 0 0)`; caret.style.left = `${share}%`; };
  const n = from.edges.length, typing = FADE + n * ERASED + PAUSE;
  const steps = [
    [0, () => { band(from); at(named, to.start); at(old, 100); caret.style.left = `${from.edges.at(-1)}%`; sheet.append(layer); }],
    [60, () => layer.classList.add("out")],                      // the photograph goes, the name stays
    [650, () => layer.classList.add("in")],                      // and the next comes
    [FADE, () => { before.forEach(b => b.remove()); layer.classList.add("typing"); }],
    ...from.edges.map((_, k) => [FADE + (k + 1) * ERASED, () => at(old, k < n - 1 ? from.edges[n - 2 - k] : from.start)]),
    [typing, () => { band(to); at(named, to.start); }],
    ...to.edges.map((share, k) => [typing + (k + 1) * TYPED, () => at(named, share)]),
    [typing + to.edges.length * TYPED + 6 * TYPED, () => { layer.classList.remove("typing"); sheet.querySelector("img").src = to.image; }],   // the cover opened is the one shown
  ];
  const begun = performance.now() - into;
  Promise.all([...layer.querySelectorAll("img")].map(i => i.decode().catch(() => {}))).then(() => {
    if (mine !== run) return;                                    // the cover has moved on meanwhile
    const past = performance.now() - begun;
    layer.classList.add("quick");                                // what is already past is set at once, without its fade
    steps.filter(([t]) => t <= past).forEach(([, f]) => f());
    requestAnimationFrame(() => requestAnimationFrame(() => layer.classList.remove("quick")));
    steps.filter(([t]) => t > past).forEach(([t, f]) => later(t - past, f));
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
