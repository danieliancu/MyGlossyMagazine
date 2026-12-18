// The front page with a title of one's own, drawn the way the print file sets it (apps/rendering/text.py): on one line,
// as large as the width and the height allow.
const WIDTH = 720, HEIGHT = 1018, MM = WIDTH / 210, PT = 25.4 / 72 * MM;
const given = document.getElementById("mastheads"), mastheads = given ? JSON.parse(given.textContent) : {};
const fonts = {};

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

export async function draw(canvas, image, title, design, look = "") {
  const m = { ...mastheads[design], ...(mastheads.looks?.[look] ?? {}) }, pen = canvas.getContext("2d", { willReadFrequently: true });
  await font(m).catch(() => {});                      // without it the title still shows, in another typeface
  canvas.width = WIDTH; canvas.height = HEIGHT;
  const scale = Math.max(WIDTH / image.width, HEIGHT / image.height);
  pen.drawImage(image, (WIDTH - image.width * scale) / 2, (HEIGHT - image.height * scale) / 2, image.width * scale, image.height * scale);
  const text = m.uppercase ? title.toUpperCase() : title;
  const set = size => { pen.font = `${size}px "${m.font}", sans-serif`; pen.letterSpacing = `${m.tracking * size}px`; };
  set(100);
  const wide = (pen.measureText(text).width - m.tracking * 100) / 100;      // of one em; nothing follows the last letter
  const size = Math.min(m.largest * PT, m.w * MM / wide, m.h * MM / (m.ascent + m.descent));
  set(size);
  pen.fillStyle = readable(m.color, patches(pen, m.x * MM, m.y * MM, m.w * MM, m.h * MM));
  pen.fillText(text, m.x * MM, m.y * MM + m.ascent * size);
}
