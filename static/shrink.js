// Photos from a phone are 5 to 15 MB. Before they are sent, the browser redraws the large ones at most LONGEST pixels on
// their long side, as JPEG: enough to look at and to arrange, and four to six times smaller. The originals follow for print, see originals.js. The rotation
// the camera noted is applied in drawing; location and other hidden data stay on the phone. Redrawing loses the moment
// of capture too, which orders the pages, so it is read first and sent beside the photo.
const LONGEST = 4000, KEEP_BYTES = 4 * 2 ** 20, QUALITY = 0.9;
const MAX_AREA = 16_000_000;        // iPhone browsers refuse larger drawing surfaces

export async function shrink(file) {
  if (!/^image\/(jpeg|png|webp)$/.test(file.type)) return { file, taken: "" };      // `shrunk` below: the original has to follow
  try {
    const taken = file.type === "image/jpeg" ? await captureDate(file) : "";
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    const { width, height } = bitmap;
    const scale = Math.min(1, LONGEST / Math.max(width, height), Math.sqrt(MAX_AREA / (width * height)));
    if (scale === 1 && file.size <= KEEP_BYTES) { bitmap.close(); return { file, taken: "" }; }
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    const pen = canvas.getContext("2d");
    pen.fillStyle = "#fff";                     // a transparent PNG becomes a photo on white, as the server would make it
    pen.fillRect(0, 0, canvas.width, canvas.height);
    pen.imageSmoothingQuality = "high";
    pen.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    const blob = await new Promise(done => canvas.toBlob(done, "image/jpeg", QUALITY));
    canvas.width = canvas.height = 0;           // frees the memory at once on phones
    if (!blob || blob.size >= file.size) return { file, taken: "" };
    const name = file.name.replace(/\.[^.]*$/, "") + ".jpg";
    return { file: new File([blob], name, { type: "image/jpeg", lastModified: file.lastModified }), taken, shrunk: true };
  } catch {
    return { file, taken: "" };                 // an old browser or an odd file: it goes as it is
  }
}

// DateTimeOriginal (0x9003) from the EXIF of a JPEG, as written there: "2024:06:01 18:30:00". Empty when there is none.
async function captureDate(file) {
  const view = new DataView(await file.slice(0, 256 * 1024).arrayBuffer());
  if (view.byteLength < 4 || view.getUint16(0) !== 0xffd8) return "";
  for (let at = 2; at + 4 <= view.byteLength;) {
    const marker = view.getUint16(at), size = view.getUint16(at + 2);
    if (marker === 0xffe1 && at + 10 <= view.byteLength && view.getUint32(at + 4) === 0x45786966) return fromTiff(view, at + 10);
    if (marker === 0xffda || (marker & 0xff00) !== 0xff00) return "";      // the picture itself begins: no EXIF before it
    at += 2 + size;
  }
  return "";
}

function fromTiff(view, start) {
  const little = view.getUint16(start) === 0x4949;
  const u16 = at => view.getUint16(start + at, little), u32 = at => view.getUint32(start + at, little);
  const find = (ifd, tag) => {
    const count = u16(ifd);
    for (let i = 0; i < count; i++) if (u16(ifd + 2 + i * 12) === tag) return ifd + 2 + i * 12;
    return -1;
  };
  try {
    const pointer = find(u32(4), 0x8769);
    if (pointer < 0) return "";
    const entry = find(u32(pointer + 8), 0x9003);
    if (entry < 0) return "";
    const length = Math.min(u32(entry + 4), 20), offset = length > 4 ? u32(entry + 8) : entry + 8;
    let text = "";
    for (let i = 0; i < length; i++) text += String.fromCharCode(view.getUint8(start + offset + i));
    return text.replace(/\0+$/, "");
  } catch {
    return "";                                  // EXIF cut short or out of the slice read
  }
}
