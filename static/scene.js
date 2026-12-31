// The moving background of the progress page. While the photographs are looked at and arranged, a faded, enlarged
// spread is laid out with the very photographs of this magazine; while the story is written, large words are typed,
// erased and typed again, drifting in four directions. The panel in front is replaced every second; this stays.
const stage = document.getElementById("scene");
const data = JSON.parse(document.getElementById("scene-data")?.textContent || "null");
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
const wait = ms => new Promise(go => setTimeout(go, ms));
const shuffle = list => list.map(v => [Math.random(), v]).sort((a, b) => a[0] - b[0]).map(p => p[1]);

// --- which scene: words while the story is written, photographs otherwise
let mode = "", run = 0;
function current() {
  const panel = document.querySelector(".job");
  return /^(Writing|Polishing)/.test(panel?.dataset.stage ?? "") ? "words" : "photos";
}
function watch() {
  const wanted = data ? current() : "";
  if (wanted && wanted !== mode) {
    mode = wanted;
    const turn = ++run;
    stage.replaceChildren();
    stage.classList.toggle("words", mode === "words");      // not "photos": that is a part of the first page in site.css
    (mode === "words" ? words : photos)(() => turn === run);
  }
}

// --- photographs: two pages, filled again and again in different ways
// Frames in per cent of one A4 page: [x, y, w, h]. "t" are text blocks: a headline and lines of text.
const LAYOUTS = [
  { p: [[0, 0, 100, 100]], t: [] },
  { p: [[8, 8, 84, 52]], t: [["h", 8, 65, 70], ["l", 8, 76, 84, 4]] },
  { p: [[8, 8, 40, 40], [52, 8, 40, 40], [8, 52, 40, 40], [52, 52, 40, 40]], t: [] },
  { p: [[0, 0, 100, 58]], t: [["h", 8, 64, 76], ["l", 8, 75, 40, 5], ["l", 52, 75, 40, 5]] },
  { p: [[8, 30, 84, 62]], t: [["h", 8, 8, 60], ["l", 8, 18, 84, 2]] },
  { p: [[8, 8, 50, 70], [62, 8, 30, 33], [62, 45, 30, 33]], t: [["l", 8, 83, 84, 2]] },
];

async function photos(alive) {
  if (!data.photos.length) return;
  const spread = document.createElement("div");
  spread.className = "spread-ghost";
  const pages = [0, 1].map(() => spread.appendChild(Object.assign(document.createElement("div"), { className: "ghost-page" })));
  stage.append(spread);
  let pool = [];
  const next = () => (pool.length ? pool : (pool = shuffle(data.photos))).pop();
  while (alive()) {
    const placed = [];
    for (const page of pages) {
      page.replaceChildren();
      const layout = LAYOUTS[Math.floor(Math.random() * LAYOUTS.length)];
      for (const [x, y, w, h] of layout.p) {
        const img = Object.assign(document.createElement("img"), { src: next(), alt: "" });
        img.className = "ghost-photo";
        Object.assign(img.style, { left: `${x}%`, top: `${y}%`, width: `${w}%`, height: `${h}%` });
        // it comes in from somewhere off its place, turned a little, and settles
        img.style.transform = `translate(${(Math.random() - .5) * 60}%, ${(Math.random() - .5) * 60}%) rotate(${(Math.random() - .5) * 14}deg) scale(1.15)`;
        page.append(img);
        placed.push(img);
      }
      for (const [kind, x, y, w, rows = 1] of layout.t) {
        const block = document.createElement("div");
        block.className = `ghost-text ${kind === "h" ? "head" : "lines"}`;
        Object.assign(block.style, { left: `${x}%`, top: `${y}%`, width: `${w}%` });
        if (kind === "h") block.dataset.text = data.words[Math.floor(Math.random() * data.words.length)];
        else for (let i = 0; i < rows; i++) block.append(Object.assign(document.createElement("i"), { style: `width:${70 + Math.random() * 30}%` }));
        page.append(block);
        placed.push(block);
      }
    }
    await wait(60);
    for (const [i, item] of placed.entries()) {            // one after another, as the pages are arranged
      setTimeout(() => {
        item.classList.add("in");
        if (item.dataset.text) type(item, item.dataset.text, 45);
      }, calm ? 0 : i * 280);
    }
    await wait(calm ? 9000 : 4200 + placed.length * 280);
    if (!alive()) return;
    placed.forEach(item => item.classList.add("out"));
    await wait(calm ? 0 : 900);
  }
}

// --- words: four lanes, typed, held, erased, and typed again while they drift
const LANES = [
  { cls: "across left", drift: [-1, 0] },      // from right to left
  { cls: "across right", drift: [1, 0] },      // from left to right
  { cls: "down", drift: [0, 1] },              // from top to bottom
  { cls: "up", drift: [0, -1] },               // from bottom to top
];

async function type(node, text, speed) {
  for (let i = 1; i <= text.length; i++) {
    node.textContent = text.slice(0, i);
    await wait(speed);
  }
}

async function words(alive) {
  let pool = [];
  const next = () => (pool.length ? pool : (pool = shuffle(data.words))).pop();
  LANES.forEach(async (lane, n) => {
    const line = Object.assign(document.createElement("div"), { className: `lane ${lane.cls}` });
    stage.append(line);
    await wait(n * 900);
    while (alive()) {
      const text = next(), duration = 2600 + text.length * 170;
      line.style.transition = "none";
      line.style.translate = `${-lane.drift[0] * 12}vw ${-lane.drift[1] * 12}vh`;
      line.getBoundingClientRect();
      if (!calm) {
        line.style.transition = `translate ${duration}ms linear`;
        line.style.translate = `${lane.drift[0] * 12}vw ${lane.drift[1] * 12}vh`;
      }
      await type(line, text, calm ? 0 : 75);
      await wait(1200);
      for (let i = text.length; i >= 0 && !calm; i--) {
        line.textContent = text.slice(0, i);
        await wait(28);
      }
      await wait(calm ? 4000 : 500);
    }
  });
}

// Last, when everything the scenes use is defined.
setInterval(watch, 400);
watch();
