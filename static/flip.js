import { wait } from "./wait.js";
// A magazine to leaf through. Wide screens show spreads, phones one page at a time. The turning sheet is made of narrow
// strips, each a little further round than the one before, so the paper bends.
const STRIPS = 12, TIME = 850, BEND = 52;
const narrow = matchMedia("(max-width: 700px)"), calm = matchMedia("(prefers-reduced-motion: reduce)");
const part = (name, ...children) => { const node = document.createElement("div"); node.className = name; node.append(...children); return node; };

export class Flip {
  constructor(stage, pages, changed, clicks = true) {   // pages: addresses of the pictures, in order
    Object.assign(this, { stage, pages, changed, at: 0, finish: null, locked: false, trip: null, rough: null });
    this.left = part("half left"); this.right = part("half right");
    this.book = part("sheets", this.left, this.right);
    stage.append(this.book);
    stage.addEventListener("click", e => {      // the end of a swipe is not a click on what lies there
      if (this.swiped) { this.swiped = false; e.stopPropagation(); e.preventDefault(); }
    }, true);
    if (clicks) stage.addEventListener("click", e => {
      const box = stage.getBoundingClientRect();
      this.turn(e.clientX > box.left + box.width / 2 ? 1 : -1);
    });
    stage.addEventListener("pointerdown", e => { this.from = e.clientX; this.swiped = false; });
    stage.addEventListener("pointerup", e => {
      const moved = e.clientX - (this.from ?? e.clientX);
      if (Math.abs(moved) > 35 && !this.locked) { this.swiped = true; this.turn(moved < 0 ? 1 : -1); setTimeout(() => { this.swiped = false; }, 0); }
    });
    narrow.addEventListener("change", () => {   // the same page stays in view
      const page = this.first;
      this.stop();
      this.wide = !narrow.matches;
      this.show(this.wide ? Math.floor((page + 1) / 2) : page);
    });
    this.wide = !narrow.matches;
  }
  get last() { return this.wide ? Math.floor(this.pages.length / 2) : this.pages.length - 1; }
  get first() { return this.wide ? Math.max(2 * this.at - 1, 0) : this.at; }            // index of the first page in view
  sides(at) { return this.wide ? [this.pages[2 * at - 1], this.pages[2 * at]] : [undefined, this.pages[at]]; }

  show(at) {
    this.at = Math.min(Math.max(at, 0), this.last);
    const [left, right] = this.sides(this.at);
    this.paint(this.left, left); this.paint(this.right, right);
    this.centre(this.at);
    if (this.trip && this.at !== this.trip.to) return;             // only passing by
    this.trip = null;
    for (const near of [this.at - 1, this.at + 1]) this.sides(near).forEach(src => { if (src) new Image().src = src; });
    const shown = [left, right].filter(Boolean).map(src => this.pages.indexOf(src) + 1);
    this.changed(shown, this.at === 0, this.at === this.last);
  }
  /** On the way past a page its small picture will do (`rough`, when there is one); it is there at once. */
  picture(src) { return src ? `url("${this.trip && this.rough && !this.trip.sharp.has(src) ? this.rough(src) : src}")` : ""; }
  paint(half, src) {
    half.style.backgroundImage = this.picture(src);
    half.classList.toggle("none", !src);
  }
  centre(at) {                                  // a closed magazine is half as wide as an open one
    const [left, right] = this.sides(at);
    this.book.style.translate = !this.wide || (left && right) ? "0" : left ? "25%" : "-25%";
  }

  stop() {                                      // whatever is turning lies down
    this.trip = null;
    this.finish?.();
  }

  /** Leaf through all the pages up to a distant one: the further it is, the faster they turn. */
  async travel(to) {
    if (this.locked) return;
    this.stop();
    const far = Math.abs(to - this.at), step = Math.sign(to - this.at);
    if (far < 2 || calm.matches) return far === 1 ? this.turn(step) : this.show(to);
    const trip = this.trip = { to, time: Math.max(Math.min(600 + 170 * far, 2800) / far, 70), sharp: new Set([...this.sides(this.at), ...this.sides(to)]) };
    this.sides(to).forEach(src => { if (src) new Image().src = src; });
    while (this.trip === trip) {
      const from = this.at;
      await this.turn(step, trip);
      if (this.trip === trip && this.at === from) { this.trip = null; this.show(from); }      // a text was opened on the way
    }
  }

  async turn(step, trip = null) {
    if (this.locked) return;
    if (!trip) this.stop();
    const from = this.at, to = from + step;
    if (to < 0 || to > this.last) return;
    if (calm.matches) return this.show(to);
    const turning = this.turning = {}, arrives = !trip || to === trip.to;
    if (arrives) await wait(Promise.race([Promise.all(this.sides(to).filter(Boolean).map(src => { const i = new Image(); i.src = src; return i.decode().catch(() => {}); })),
                        new Promise(done => setTimeout(done, 1500))]));
    if (this.turning !== turning || this.at !== from || this.locked) return;

    const on = step > 0, [lower, upper] = on ? [from, to] : [to, from];
    const w = this.right.offsetWidth, h = this.right.offsetHeight, s = w / STRIPS;
    const leaf = part("leaf"), strips = [];
    let parent = leaf;
    for (let i = 0; i < STRIPS; i++) {
      // Each face reaches a little under its neighbours, so no light shows between the strips.
      const front = part("face"), back = part("face back"), strip = part("strip", front, back);
      strip.style.cssText = `left:${i ? s : 0}px;width:${s}px;height:${h}px`;
      const face = (node, src, x) => { node.style.cssText = `background-image:${this.picture(src) || "none"};background-size:${w}px ${h}px;background-position:${1 - x}px 0`; };
      face(front, this.sides(lower)[1], i * s);
      face(back, this.wide ? this.sides(upper)[0] : undefined, w - (i + 1) * s);
      parent.append(strip);
      strips.push(strip);
      parent = strip;
    }
    // what lies under the turning sheet
    this.paint(this.left, this.sides(lower)[0]);
    this.paint(this.right, this.sides(upper)[1]);
    this.book.append(leaf);
    this.book.classList.add("turning");
    this.centre(to);

    const draw = t => {                         // t: 0 lies on the right, 1 on the left
      const bend = BEND * Math.sin(Math.PI * t), start = -180 * t - bend / 2;
      strips.forEach((strip, i) => {
        const angle = start + bend * i / (STRIPS - 1);
        strip.style.transform = `rotateY(${i ? bend / (STRIPS - 1) : start}deg)`;
        strip.style.setProperty("--dim", (.42 * Math.abs(Math.sin(angle * Math.PI / 180)) ** 1.4).toFixed(3));
      });
      this.book.style.setProperty("--cast", Math.sin(Math.PI * t).toFixed(3));
    };
    draw(on ? 0 : 1);
    const began = performance.now(), time = trip?.time ?? TIME;
    let frame, lies;
    const over = new Promise(done => { lies = done; });
    this.finish = () => {
      cancelAnimationFrame(frame);
      this.finish = null;
      this.show(to);
      leaf.remove();
      this.book.classList.remove("turning");
      this.book.style.setProperty("--cast", 0);
      lies();
    };
    const step_ = now => {
      const p = Math.min(Math.max((now - began) / time, 0), 1), eased = trip ? p : p < .5 ? 2 * p * p : 1 - (2 - 2 * p) ** 2 / 2;
      if (p === 1) return this.finish?.();
      draw(on ? eased : 1 - eased);
      frame = requestAnimationFrame(step_);
    };
    frame = requestAnimationFrame(step_);
    return over;
  }
}
