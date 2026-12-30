import { shrink } from "./shrink.js";

// Requests to this application. When it asks for a human check, the small puzzle is solved and the request repeated.
const token = () => document.querySelector("[name=csrfmiddlewaretoken]")?.value ?? document.cookie.match(/_csrf=([^;]+)/)?.[1] ?? "";

export async function solve({ nonce, bits }) {
  const text = new TextEncoder();
  for (let n = 0; ; n++) {
    const hash = new DataView(await crypto.subtle.digest("SHA-256", text.encode(`${nonce}:${n}`)));
    if (hash.getUint32(0) >>> (32 - bits) === 0) return String(n);
  }
}

export async function prove(challenge) {
  const body = new FormData();
  body.set("answer", await solve(challenge));
  const response = await fetch(document.body.dataset.human, { method: "POST", body, headers: { "X-CSRFToken": token() } });
  return response.ok;
}

let checking = null;   // several uploads at once share one check

export async function post(url, fields = {}, again = true) {
  const body = new FormData();
  for (const [name, value] of Object.entries(fields)) body.set(name, value);
  let response;
  try {
    response = await fetch(url, { method: "POST", body, headers: { "X-CSRFToken": token(), Accept: "application/json" } });
  } catch {
    return { ok: false, status: 0, error: "We cannot be reached right now. Check your connection and try again." };
  }
  const raw = await response.text();
  let data = null;
  try { data = JSON.parse(raw); } catch { /* a page fragment */ }
  if (response.status === 403 && data?.challenge && again) {
    checking ??= prove(data.challenge).finally(() => setTimeout(() => (checking = null), 500));
    await checking;
    return post(url, fields, data.challenge && again === true ? "last" : false);
  }
  const error = response.ok ? "" : data?.error || (response.status < 500 && response.status !== 403 && raw.length < 300 && raw) || "Something went wrong. Please try again.";
  const note = response.headers.get("X-Note") || "";
  return { note, ok: response.ok, status: response.status, data, text: raw, error };
}

// One photo, made smaller before it leaves the phone, see shrink.js.
export async function send(url, { file: whole, words = "", cover }) {
  const { file, taken, shrunk } = await shrink(whole);
  const reply = await post(url, { photo: file, text: words, ...(taken && { taken }), ...(shrunk && { shrunk: "1" }), ...(cover && { cover: "1" }) });
  if (reply.ok && reply.data?.original) await (await import(document.body.dataset.later)).keep(reply.data.original, reply.data.id, whole);
  return reply;
}

// Send [{file, words}] a few at a time. Returns [{item, error, final}] for every one that did not arrive, also for those that
// were not tried any more. `final`: sending the same photo again would not help. `stopped`: asked before each photo; the rest is not sent.
export async function upload(url, files, progress, stopped = () => false, trying = () => {}) {
  const waiting = [...files], failed = [];
  let done = 0;
  const work = async () => {
    for (let next; !stopped() && (next = waiting.shift());) {
      const item = next;
      trying(item);
      const reply = await send(url, item);
      if (!reply.ok) failed.push({ item, error: reply.error, final: [409, 413, 422].includes(reply.status) });
      if (reply.data?.limit || reply.status === 429 || reply.status === 0)
        failed.push(...waiting.splice(0).map(item => ({ item, error: reply.error, final: !!reply.data?.limit })));
      progress(++done, files.length);
    }
  };
  await Promise.all([work(), work(), work()]);
  return failed;
}
