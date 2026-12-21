// Choose photographs. Above the limit the user decides which ones count; the others never leave the computer.
const MANY = 400;
export const touch = matchMedia("(hover: none) and (pointer: coarse)").matches;      // as .by-touch in site.css

export class Picker {
  constructor(root, limit, maxMb, why, minPx = 0) {           // minPx: the shortest side a photo needs
    Object.assign(this, { limit, maxMb, why, minPx, rows: [] });
    this.count = root.querySelector(".count");
    this.thumbs = root.querySelector(".thumbs");
    this.more = root.querySelector(".add");   // stays last, after the photos
    const input = root.querySelector("input[type=file]"), drop = root.querySelector(".drop");
    input.addEventListener("change", () => { this.add(input.files); input.value = ""; });
    drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("over"); });
    drop.addEventListener("dragleave", e => { if (!drop.contains(e.relatedTarget)) drop.classList.remove("over"); });
    drop.addEventListener("drop", e => { e.preventDefault(); drop.classList.remove("over"); this.add(e.dataTransfer.files); });
    this.drawing = Promise.resolve();
  }
  get chosen() { return this.rows.filter(r => r.box.checked).map(r => ({ file: r.file, words: r.words.value, cover: r === this.cover })); }
  // Whole folders and archives hold other things too: those are counted, not listed one by one.
  addAll(files, others = 0) {
    const fit = files.filter(f => f.size <= this.maxMb * 2 ** 20), shown = fit.slice(0, MANY);
    others += files.length - fit.length;
    this.add(shown);
    if (others) this.refused.push(`${others} other ${others === 1 ? "file was" : "files were"} left out.`);
    if (fit.length > MANY) this.refused.push(`The first ${MANY} of ${fit.length} photos are shown. Choose a smaller folder to see others.`);
    if (!fit.length) this.refused.push("There are no JPEG, PNG or WebP photos in it.");
    this.update();
  }
  add(files) {
    const refused = [];
    for (const file of files) {
      if (!/^image\/(jpeg|png|webp)$/.test(file.type)) { refused.push(`${file.name} is not a JPEG, PNG or WebP photo.`); continue; }
      if (file.size > this.maxMb * 2 ** 20) { refused.push(`${file.name} is larger than ${this.maxMb} MB.`); continue; }
      if (this.rows.some(r => r.file.name === file.name && r.file.size === file.size && r.file.lastModified === file.lastModified)) continue;
      const label = document.createElement("label"), box = document.createElement("input"), canvas = document.createElement("canvas");
      label.className = "thumb";
      box.type = "checkbox";
      box.setAttribute("aria-label", file.name);
      label.title = file.name;
      box.checked = this.chosen.length < this.limit;
      box.addEventListener("change", () => { row.own = true; this.update(); });
      label.append(box, canvas);
      const words = Object.assign(document.createElement("textarea"), { rows: 2, maxLength: 4000, placeholder: "Who, where, when? (optional)" });
      words.setAttribute("aria-label", `Your words for ${file.name}`);
      const card = document.createElement("div");
      card.className = "card-photo";
      card.append(label, words);
      this.thumbs.insertBefore(card, this.more);
      const row = { file, box, words, canvas };
      this.rows.push(row);
      row.drawn = this.drawing = this.drawing.then(() => this.measure(row)).then(() => draw(file, canvas));   // one at a time keeps memory low
    }
    this.refused = refused;
    this.update();
  }
  // The server keeps a picture sent twice only once: the same file under two names (a "Copy") is counted once here too.
  async fingerprint(row) {
    if (!globalThis.crypto?.subtle) return;
    try {
      const digest = await crypto.subtle.digest("SHA-256", await row.file.arrayBuffer());
      row.sha = [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, "0")).join("");
    } catch { return; }
    if (!this.rows.some(r => r !== row && !r.same && r.sha === row.sha)) return;
    row.same = true;
    this.leave(row);
  }
  leave(row) {                                          // a photo that cannot count: one that had no room takes its place
    row.box.checked = false;
    const free = this.rows.find(r => !r.box.checked && !r.small && !r.same && !r.own);
    if (free && this.chosen.length < this.limit) free.box.checked = true;
    this.update();
  }
  async measure(row) {                                  // the server refuses small ones: say so before they are counted on
    await this.fingerprint(row);
    if (row.same || !this.minPx) return;
    const image = new Image();
    image.src = URL.createObjectURL(row.file);
    await new Promise(done => { image.onload = image.onerror = done; });
    URL.revokeObjectURL(image.src);
    if (!image.naturalWidth || Math.min(image.naturalWidth, image.naturalHeight) >= this.minPx) return;
    row.small = true;
    this.leave(row);
  }
  update() {
    const n = this.chosen.length, small = this.rows.filter(r => r.small).length, same = this.rows.filter(r => r.same).length;
    const total = this.rows.length - small - same;
    this.same = same;
    this.rows.forEach(r => { r.box.disabled = r.small || r.same || !r.box.checked && n >= this.limit; r.words.disabled = !r.box.checked; });
    this.more.classList.toggle("small-add", this.rows.length > 0);
    this.more.querySelector("b").textContent = total ? "Add photos" : touch ? "Choose from your gallery" : "Choose photos";
    const parts = [];
    if (total) parts.push(`${n} of ${total} photos will be used.`);
    if (total > this.limit) parts.push(`${this.why} Untick a photo to choose another one instead.`);
    if (same) parts.push(`${same} ${same === 1 ? "photo is the same picture as another one" : "photos are the same picture as others"}: we keep each picture once.`);
    if (small) parts.push(`${small} ${small === 1 ? "photo is" : "photos are"} too small and cannot be used: the shortest side needs ${this.minPx} pixels.`);
    this.count.textContent = [...parts, ...(this.refused || [])].join(" ");
    this.changed?.();
  }
}

async function draw(file, canvas) {
  try {
    const image = await createImageBitmap(file, { resizeHeight: 180, resizeQuality: "medium", imageOrientation: "from-image" });
    canvas.width = image.width; canvas.height = image.height;
    canvas.getContext("2d").drawImage(image, 0, 0);
    image.close();
  } catch { canvas.replaceWith(Object.assign(document.createElement("span"), { textContent: file.name })); }
}
