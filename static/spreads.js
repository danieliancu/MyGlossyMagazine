// The spreads of the magazine, small, beside the open one: one goes to them and moves them. The cover and the
// back stay where they are. What is shown comes from the pages themselves (#pages), so the two never differ.
const icon = path => `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="${path}"/></svg>`;
const UP = icon("M3 10.500L8 5.500l5 5"), DOWN = icon("M3 5.500l5 5 5-5");
const make = (name, fields = {}, ...children) => { const node = Object.assign(document.createElement(name), fields); node.append(...children); return node; };

export class Spreads {
  /** go(index) opens a spread; change(fields, index) sends a change and says whether it was made. */
  constructor(panel, sheets, go, change) {
    Object.assign(this, { panel, sheets, go, change, list: panel.querySelector("ol"), at: 0, held: null, dragged: null, dropped: false });
    const opener = document.getElementById("spreads-open");
    const unfold = open => { panel.classList.toggle("unfolded", open); opener.setAttribute("aria-expanded", open); if (open) this.reveal(); };
    opener.addEventListener("click", () => unfold(!panel.classList.contains("unfolded")));
    panel.querySelector(".shut").addEventListener("click", () => { unfold(false); opener.focus(); });
    this.fold = () => unfold(false);
    document.addEventListener("keydown", e => { if (e.key === "Escape" && panel.classList.contains("unfolded")) unfold(false); });
    this.list.addEventListener("click", e => this.click(e));
    this.list.addEventListener("pointerdown", e => {       // with a finger the list scrolls; there the arrows move a spread
      const row = e.target.closest("li[data-key]");
      if (row && e.button === 0 && e.pointerType !== "touch" && !e.target.closest(".tools")) this.held = { row, y: e.clientY };
    });
    this.list.addEventListener("pointermove", e => {
      if (!this.held) return;
      if (!this.dragged) {
        if (Math.abs(e.clientY - this.held.y) < 6) return;         // a trembling click is not a move
        this.dragged = this.held.row;
        this.list.setPointerCapture(e.pointerId);
        this.dragged.classList.add("dragged");
      }
      const box = this.list.getBoundingClientRect();               // near an end of the list it scrolls on
      this.list.scrollTop += e.clientY < box.top + 40 ? -12 : e.clientY > box.bottom - 40 ? 12 : 0;
      this.mark(this.before(e.clientY));
    });
    for (const name of ["pointerup", "pointercancel"]) window.addEventListener(name, e => {
      const from = this.dragged;
      this.held = this.dragged = null;
      if (!from) return;
      this.dropped = true;                                         // the click that follows opens nothing
      setTimeout(() => { this.dropped = false; }, 0);
      from.classList.remove("dragged");
      this.mark(null);
      const to = this.before(e.clientY);
      if (name === "pointerup" && to !== from && to !== from.nextElementSibling) this.move(from, to);
    });
    this.draw();
  }

  /** The spread above which a dragged one would land; the back, when it is the last. */
  before(y) {
    const rows = [...this.list.children].slice(1);               // never before the cover
    return rows.find(row => { const box = row.getBoundingClientRect(); return y < box.top + box.height / 2; }) ?? rows.at(-1);
  }
  mark(row) {
    this.list.querySelector(".landing")?.classList.remove("landing");
    row?.classList.add("landing");
  }

  draw() {
    const sheets = this.sheets(), groups = sheets.length ? [[0]] : [];
    for (let i = 1; i < sheets.length; i += 2) groups.push(i + 1 < sheets.length ? [i, i + 1] : [i]);
    const rows = groups.map((pages, n) => {
      const fixed = n === 0 || n === groups.length - 1, numbers = pages.map(i => i + 1);
      const name = numbers.length > 1 ? `pages ${numbers[0]} and ${numbers[1]}` : `page ${numbers[0]}`;
      const label = n === 0 ? "Cover" : fixed ? "Back" : numbers.join("–");
      const go = make("button", { type: "button", className: "go" },
        make("span", { className: "sheets-small" }, ...pages.map(i => make("img", { src: `${sheets[i].querySelector("img").src}?size=small`, alt: "", width: 100, height: 141, loading: "lazy", draggable: false }))),
        make("span", { className: "numbers", textContent: label }));
      go.setAttribute("aria-label", `Go to ${fixed ? label.toLowerCase() : name}`);
      const row = make("li", {}, go);
      if (fixed) return row;
      row.dataset.key = sheets[pages[0]].closest(".unit").id.slice(1);
      const tool = (act, text, picture, off) => { const b = make("button", { type: "button", title: text, innerHTML: picture, disabled: off }); b.dataset.act = act; b.setAttribute("aria-label", `${text}: ${name}`); return b; };
      row.append(make("span", { className: "tools" }, tool("up", "Move up", UP, n === 1), tool("down", "Move down", DOWN, n === groups.length - 2)));
      return row;
    });
    this.list.replaceChildren(...rows);
    this.show(this.at);
  }

  show(index) {
    this.at = index;
    [...this.list.children].forEach((row, i) => row.querySelector(".go").toggleAttribute("aria-current", i === index));
    this.reveal();
  }
  reveal() {                                  // scrolls the panel only, never the page
    const row = this.list.children[this.at], box = this.list;
    if (!row || !box.clientHeight) return;
    const top = row.offsetTop - box.offsetTop;
    if (top < box.scrollTop || top + row.offsetHeight > box.scrollTop + box.clientHeight) box.scrollTop = top - (box.clientHeight - row.offsetHeight) / 2;
  }

  async click(event) {
    const row = event.target.closest("li"), button = event.target.closest("button");
    if (!button || this.dropped) return;
    const index = [...this.list.children].indexOf(row);
    if (button.classList.contains("go")) { this.go(index); return; }
    const act = button.dataset.act;
    await this.move(row, act === "up" ? row.previousElementSibling : row.nextElementSibling.nextElementSibling);
    const moved = this.list.querySelector(`[data-key="${row.dataset.key}"]`);      // the keyboard goes on with the same spread
    (moved?.querySelector(`[data-act="${act}"]:enabled`) ?? moved?.querySelector(".go"))?.focus({ preventScroll: true });
  }
  move(row, before) {
    const rows = [...this.list.children], from = rows.indexOf(row), to = rows.indexOf(before);
    return this.send({ move: row.dataset.key, before: before.dataset.key ?? "" }, to > from ? to - 1 : to);
  }
  async send(fields, index) {
    if (this.panel.getAttribute("aria-busy") === "true") return;                    // one after the other
    this.panel.setAttribute("aria-busy", "true");
    try { await this.change(this.panel.dataset.arrange, fields, index); } finally { this.panel.removeAttribute("aria-busy"); }
  }
}
