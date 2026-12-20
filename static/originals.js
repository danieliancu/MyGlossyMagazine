// Large photographs go to the magazine smaller, see shrink.js. Their originals follow from here, for print: they are kept in
// this browser until they have arrived, so that they go on from any page of the site, also after it was closed.
import { post } from "./api.js";

const FLAG = "originals", AT_ONCE = 2;
let running = null, failing = 0;
const held = new Map();                          // what the browser could not keep: only as long as this page is open

const open = () => new Promise((done, fail) => {
  const asked = indexedDB.open("originals", 1);
  asked.onupgradeneeded = () => asked.result.createObjectStore("files", { keyPath: "id" }).createIndex("url", "url");
  asked.onsuccess = () => done(asked.result);
  asked.onerror = asked.onblocked = () => fail(asked.error);
});
async function store(mode, work) {
  const db = await open();
  try {
    return await new Promise((done, fail) => {
      const change = db.transaction("files", mode), asked = work(change.objectStore("files"));
      change.oncomplete = () => done(asked?.result);
      change.onerror = change.onabort = () => fail(change.error);
    });
  } finally { db.close(); }
}
const flagged = () => { try { return localStorage.getItem(FLAG); } catch { return null; } };
const ids = async () => flagged() ? await store("readonly", files => files.getAllKeys()).catch(() => []) : [];
export const unkept = () => held.size;

// One original to send later. `url`: where it goes, `id`: the photograph it belongs to.
export async function keep(url, id, file) {
  try {
    await store("readwrite", files => files.put({ id, url, file }));
    localStorage.setItem(FLAG, "1");
  } catch { held.set(id, { id, url, file }); }   // a private window, or a full device
  pump();
}

// How many of this magazine are still on this device.
export async function left(url) {
  const kept = flagged() ? await store("readonly", files => files.index("url").count(url)).catch(() => 0) : 0;
  return kept + [...held.values()].filter(row => row.url === url).length;
}

async function drain() {
  const taken = new Set();
  const work = async () => {
    for (;;) {
      const id = [...held.keys(), ...await ids()].find(one => !taken.has(one));
      if (!id) return;
      taken.add(id);
      const row = held.get(id) ?? await store("readonly", files => files.get(id)).catch(() => null);
      if (!row) continue;
      const reply = await post(row.url, { photo: row.file, id });
      if (reply.ok || [404, 413, 422].includes(reply.status)) {         // it arrived, or it never will: the magazine asks for it again
        held.delete(id);
        await store("readwrite", files => files.delete(id)).catch(() => {});
        failing = 0;
        dispatchEvent(new CustomEvent("original", { detail: { url: row.url, ...reply.data } }));
      } else { failing++; return; }
    }
  };
  await Promise.all(Array.from({ length: AT_ONCE }, work));
  if (!held.size && !(await ids()).length) { try { localStorage.removeItem(FLAG); } catch { /* it was never there */ } }
  else if (failing) setTimeout(pump, Math.min(5000 * 2 ** failing, 300000));
}
export function pump() {
  running ??= (navigator.locks ? navigator.locks.request("originals", { ifAvailable: !held.size }, lock => lock && drain()) : drain())   // one tab at a time
    .catch(() => {}).finally(() => { running = null; if (!failing) again(); });
}
async function again() { if (held.size || (await ids()).length) setTimeout(pump, 3000); }       // some came in the meantime, or another tab has them
if (flagged()) pump();
addEventListener("online", () => { failing = 0; pump(); });

// --- where the page shows how far they are: [data-originals="where to ask"] with a <b> for the count
const places = () => [...document.querySelectorAll("[data-originals]")];
async function look() {
  for (const place of places()) {
    const url = place.dataset.originals, reply = await fetch(url, { headers: { Accept: "application/json" } }).then(r => r.json()).catch(() => null);
    if (reply) show(place, reply, await left(url));
  }
}
function show(place, { left: missing, total }, here) {
  place.querySelectorAll("b").forEach(b => { b.textContent = `${total - missing} of ${total}`; });
  const bar = place.querySelector("progress");
  if (bar) bar.value = total ? 100 * (total - missing) / total : 100;
  const lost = missing > 0 && !here;              // nothing on this device will send them
  place.querySelectorAll("[data-lost]").forEach(e => { e.hidden = !lost; });
  place.querySelectorAll("[data-coming]").forEach(e => { e.hidden = lost; });
  if (!missing || lost && place.dataset.lost === "go") {
    const next = place.dataset.next;
    delete place.dataset.originals;
    if (next) location.replace(next);
  }
}
let soon = 0;
addEventListener("original", () => { clearTimeout(soon); soon = setTimeout(look, 150); });
const watch = () => { if (places().length) look(); };
watch();
setInterval(() => { if (!document.hidden) watch(); }, 5000);
document.addEventListener("htmx:afterSwap", watch);

// --- the files are no longer on this device: they can be chosen again, and the server finds out which is which
document.addEventListener("change", async event => {
  const input = event.target.closest("input[data-again]");
  if (!input) return;
  const said = document.querySelector("[data-again-said]"), url = input.dataset.again, files = [...input.files];
  input.value = "";
  let state = null, wrong = 0;
  for (const [i, file] of files.entries()) {
    said.textContent = `Saving ${i + 1} of ${files.length}...`;
    const reply = await post(url, { photo: file });
    if (reply.data?.left !== undefined) state = reply.data;
    if (!reply.ok) wrong++;
    if (reply.status === 0) break;
  }
  if (state?.left === 0) { location.reload(); return; }
  said.textContent = `${state ? `${state.left} ${state.left === 1 ? "original is" : "originals are"} still missing.` : "They did not arrive."}${wrong ? ` ${wrong} of the files ${wrong === 1 ? "was" : "were"} not among them.` : ""}`;
});
