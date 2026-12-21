// The front page with a title of one's own, drawn the way the print file sets it (apps/rendering/text.py): on one line,
// as large as the width and the height allow.
const WIDTH = 720, HEIGHT = 1018, MM = WIDTH / 210, PT = 25.4 / 72 * MM;
const given = document.getElementById("mastheads"), mastheads = given ? JSON.parse(given.textContent) : {};
const fonts = {}, spaced = {}, newest = new WeakMap();

function font({ font: name, file }) {
  return fonts[name] ??= new FontFace(name, `url("${file}")`).load().then(face => document.fonts.add(face));
}

// The same choice as apps/magazines/looks.py: the look's colour when it can be read on the photograph, else white or ink.
const channel = c => (c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
const luminance = ([r, g, b]) => 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
const contrast = (a, b) => { const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
// contrast with the patches beneath, leaving out the worst tenth
const legible = (colour, beneath) => beneath.map(p => contrast(rgb(colour), p)).sort((a, b) => a - b)[Math.floor(beneath.length / 10)];
function readable(preferred, beneath) {
  for (const colour of [preferred, "#FFFFFF", "#12212B"]) if (legible(colour, beneath) >= 3) return colour;
  return legible("#FFFFFF", beneath) > legible("#12212B", beneath) ? "#FFFFFF" : "#12212B";
}
function patches(pen, x, y, w, h, across = 12, down = 4) {
  const found = [];
  for (let j = 0; j < down; j++) for (let i = 0; i < across; i++) {
    const data = pen.getImageData(Math.round(x + i * w / across), Math.round(y + j * h / down),
      Math.max(Math.round(w / across), 1), Math.max(Math.round(h / down), 1)).data, sum = [0, 0, 0];
    for (let k = 0; k < data.length; k += 4) { sum[0] += data[k]; sum[1] += data[k + 1]; sum[2] += data[k + 2]; }
    found.push(sum.map(v => v / (data.length / 4)));
  }
  return found;
}

// The letters spaced by eye, as the print file has them; without an answer the font's own spacing is used.
function letters(look, title, design = "", cover = "") {
  const address = `${mastheads.letters}?${new URLSearchParams({ look, title, design, cover })}`;
  return spaced[address] ??= fetch(address).then(r => r.ok ? r.json() : null).catch(() => { delete spaced[address]; return null; });
}

// The shadow round the letters, drawn as the print file draws it (apps/rendering/pdf.py, _glow): the line again in rings.
const GLOW_REACH = 0.16, GLOW_RINGS = [0.35, 0.7, 1], GLOW_TURNS = 12, GLOW_OVERLAP = 0.35;
function glow(pen, drawLine, size, shade, strength) {
  const k = GLOW_RINGS.length * GLOW_TURNS, alpha = Math.min(1 - (1 - strength) ** (1 / (k * GLOW_OVERLAP)), 0.6);
  pen.save();
  pen.fillStyle = shade; pen.globalAlpha = alpha;
  for (const ring of GLOW_RINGS) for (let n = 0; n < GLOW_TURNS; n++) {
    const turn = 2 * Math.PI * n / GLOW_TURNS;
    drawLine(size * GLOW_REACH * ring * Math.cos(turn), -size * GLOW_REACH * ring * Math.sin(turn));
  }
  pen.restore();
}

// `cover`: the sample's address under static/ (covers/<design>/<look>.webp): the colour and the shadow are then the ones the
// print file would have on that photo, decided by us; without it the colour is chosen here, as before.
export async function draw(canvas, image, title, design, look = "", cover = "") {
  const m = { ...mastheads[design], ...(mastheads.looks?.[look] ?? {}) }, pen = canvas.getContext("2d", { willReadFrequently: true });
  const turn = {};
  newest.set(canvas, turn);
  const [, by] = await Promise.all([font(m).catch(() => {}), m.even ? letters(look, title, design, cover) : null]);      // without the font the title still shows, in another typeface
  if (newest.get(canvas) !== turn) return;            // a newer title is on its way
  canvas.width = WIDTH; canvas.height = HEIGHT;
  const scale = Math.max(WIDTH / image.width, HEIGHT / image.height);
  pen.drawImage(image, (WIDTH - image.width * scale) / 2, (HEIGHT - image.height * scale) / 2, image.width * scale, image.height * scale);
  const places = by?.advances.length ? by.advances : null, text = places ? by.text : m.uppercase ? title.toUpperCase() : title;
  const set = size => { pen.font = `${size}px "${m.font}", sans-serif`; pen.letterSpacing = `${m.tracking * size}px`; };
  set(100);
  const wide = places ? places.reduce((sum, a) => sum + a + m.tracking, -m.tracking) : (pen.measureText(text).width - m.tracking * 100) / 100;      // of one em; nothing follows the last letter
  const size = Math.min(m.largest * PT, m.w * MM / wide, m.h * MM / (m.ascent + m.descent));
  set(size);
  const colour = by?.color || readable(m.color, patches(pen, m.x * MM, m.y * MM, m.w * MM, (m.ascent + m.descent) * size));      // only the line it stands on, as in print
  const line = m.y * MM + m.ascent * size;
  const drawLine = (dx = 0, dy = 0) => {
    if (!places) { pen.fillText(text, m.x * MM + dx, line + dy); return; }
    let x = m.x * MM + dx;
    Array.from(text).forEach((letter, i) => { pen.fillText(letter, x, line + dy); x += (places[i] + m.tracking) * size; });
  };
  if (by?.shadow && by.strength) glow(pen, drawLine, size, by.shadow, by.strength);
  pen.fillStyle = colour;
  drawLine();
}
