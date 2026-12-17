// The front page with a title of one's own, drawn the way the print file sets it (apps/rendering/text.py): on one line,
// as large as the width and the height allow.
const WIDTH = 720, HEIGHT = 1018, MM = WIDTH / 210, PT = 25.4 / 72 * MM;
const given = document.getElementById("mastheads"), mastheads = given ? JSON.parse(given.textContent) : {};
const fonts = {};

function font(design) {
  const { font: name, file } = mastheads[design];
  return fonts[name] ??= new FontFace(name, `url("${file}")`).load().then(face => document.fonts.add(face));
}

export async function draw(canvas, image, title, design) {
  const m = mastheads[design], pen = canvas.getContext("2d");
  await font(design).catch(() => {});                 // without it the title still shows, in another typeface
  canvas.width = WIDTH; canvas.height = HEIGHT;
  const scale = Math.max(WIDTH / image.width, HEIGHT / image.height);
  pen.drawImage(image, (WIDTH - image.width * scale) / 2, (HEIGHT - image.height * scale) / 2, image.width * scale, image.height * scale);
  const text = m.uppercase ? title.toUpperCase() : title;
  const set = size => { pen.font = `${size}px "${m.font}", sans-serif`; pen.letterSpacing = `${m.tracking * size}px`; };
  set(100);
  const wide = (pen.measureText(text).width - m.tracking * 100) / 100;      // of one em; nothing follows the last letter
  const size = Math.min(m.largest * PT, m.w * MM / wide, m.h * MM / (m.ascent + m.descent));
  set(size);
  pen.fillStyle = m.color;
  pen.fillText(text, m.x * MM, m.y * MM + m.ascent * size);
}
