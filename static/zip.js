// The photographs in a ZIP file, read here in the browser: nothing else in it is opened or sent anywhere.
const TYPES = { jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", webp: "image/webp" };
export const typeOf = name => TYPES[name.split(".").pop().toLowerCase()];

export async function unzip(zip, maxBytes) {
  const view = async (from, to) => new DataView(await zip.slice(from, to).arrayBuffer());
  const start = Math.max(0, zip.size - 65557), tail = await view(start, zip.size);
  let end = tail.byteLength - 22;
  while (end >= 0 && tail.getUint32(end, true) !== 0x06054b50) end--;
  if (end < 0) throw new Error(`${zip.name} is not a ZIP file.`);
  const size = tail.getUint32(end + 12, true), offset = tail.getUint32(end + 16, true);
  if (offset === 0xffffffff || tail.getUint16(end + 10, true) === 0xffff) throw new Error(`${zip.name} is too large. Extract it and choose the folder instead.`);
  const list = await view(offset, offset + size), photos = [];
  let others = 0;
  for (let at = 0; at + 46 <= list.byteLength && list.getUint32(at, true) === 0x02014b50;) {
    const word = n => list.getUint16(at + n, true), long = n => list.getUint32(at + n, true);
    const [flags, method, time, date, packed, full, nameLength, extra, comment, head] = [word(8), word(10), word(12), word(14), long(20), long(24), word(28), word(30), word(32), long(42)];
    const path = new TextDecoder().decode(new Uint8Array(list.buffer, at + 46, nameLength));
    at += 46 + nameLength + extra + comment;
    if (path.endsWith("/")) continue;
    const name = path.split("/").pop(), type = typeOf(name);
    if (!type || name.startsWith(".") || path.startsWith("__MACOSX/") || flags & 1 || ![0, 8].includes(method) || full > maxBytes) { others++; continue; }
    const local = await view(head, head + 30), from = head + 30 + local.getUint16(26, true) + local.getUint16(28, true);
    const raw = zip.slice(from, from + packed, type);
    const data = method ? await new Response(raw.stream().pipeThrough(new DecompressionStream("deflate-raw"))).blob() : raw;
    const when = new Date(1980 + (date >> 9), (date >> 5 & 15) - 1, date & 31, time >> 11, time >> 5 & 63, (time & 31) * 2);
    photos.push(new File([data], name, { type, lastModified: +when || 0 }));
  }
  return { photos, others };
}
