// Uses the editor like a person and takes a picture of every frame, 25 for a second: started by make.py.
// The scenes are at the end. They find buttons by their words and places by their names, so when those change in the editor, change them here.
import { spawn } from "node:child_process";
import fs from "node:fs";

const [BOX, SITE, BROWSER, PORT, NAMES] = process.argv.slice(2);
const I = JSON.parse(fs.readFileSync(`${BOX}/magazine.json`, "utf8"));
const W = 1120, H = 800;

// --- the browser
const browser = spawn(BROWSER, ["--headless=new", "--disable-gpu", "--no-first-run", `--user-data-dir=${BOX}/browser`, `--remote-debugging-port=${PORT}`, "about:blank"]);
const end = code => { browser.kill(); process.exit(code); };
process.on("uncaughtException", e => { console.error(e); end(1); });
process.on("unhandledRejection", e => { console.error(e); end(1); });
const wait = ms => new Promise(done => setTimeout(done, ms));
let tabs;
for (let i = 0; i < 150 && !tabs; i++) { try { tabs = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json(); } catch { await wait(200); } }
if (!tabs) throw new Error("The browser did not start.");
const socket = new WebSocket(tabs.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(done => { socket.onopen = done; });
let asked = 0;
const answers = new Map();
socket.onmessage = message => {
  const data = JSON.parse(message.data);
  if (data.id) { answers.get(data.id)?.(data); answers.delete(data.id); }
  else if (data.method === "Page.javascriptDialogOpening") send("Page.handleJavaScriptDialog", { accept: true });
};
const send = (method, params = {}) => new Promise(done => { answers.set(++asked, done); socket.send(JSON.stringify({ id: asked, method, params })); });
const js = async code => {
  const { result } = await send("Runtime.evaluate", { expression: code, awaitPromise: true, returnByValue: true });
  if (result.exceptionDetails) throw new Error(`${result.exceptionDetails.exception?.description?.slice(0, 200)}\n  in ${code.slice(0, 200)}`);
  return result.result.value;
};
const until = async code => {
  for (let i = 0; i < 250; i++) { if (await js(code)) return; await wait(60); }
  throw new Error(`This never came true: ${code}`);
};
const mouse = (type, x, y, more = {}) => send("Input.dispatchMouseEvent", { type, x, y, ...more });

// --- the camera: "cam" is the part of the page that is seen, "cur" the pointer. Both move from frame to frame.
const FULL = { x: 0, y: 0, w: W };
let n = 0, folder = "", last = "", cam = FULL, cur = { x: 0, y: 0 };
const ease = t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
const next = () => `${folder}/${String(n++).padStart(4, "0")}.jpg`;
async function frame() {
  await js(`window.__cur?.(${cur.x}, ${cur.y})`);
  const height = cam.w * H / W;
  const clip = { x: Math.max(0, Math.min(W - cam.w, cam.x)), y: Math.max(0, Math.min(H - height, cam.y)), width: cam.w, height, scale: W / cam.w / 2 };
  const { result } = await send("Page.captureScreenshot", { format: "jpeg", quality: 95, clip });
  fs.writeFileSync(last = next(), Buffer.from(result.data, "base64"));
}
async function hold(seconds) { await frame(); const still = last; for (let k = 1; k < seconds * 25; k++) fs.copyFileSync(still, next()); }

// A browser without a window shows no pointer, so one is drawn on the page, with a red ring for a click. It is a popover, to lie over dialogs.
const pointer = `(() => {
  if (window.__cur) return __top();
  const p = document.createElement("div");
  p.popover = "manual";
  p.style.cssText = "position:fixed;inset:0 auto auto 0;margin:0;padding:0;border:0;background:none;overflow:visible;pointer-events:none;width:30px;height:30px";
  p.innerHTML = '<i style="position:absolute;left:-21px;top:-21px;width:46px;height:46px;border-radius:50%;background:#c42e1c55;opacity:0"></i><svg viewBox="0 0 24 24" width="30" height="30" style="position:absolute;left:-3px;top:-2px;filter:drop-shadow(0 2px 3px #0006)"><path d="M3 2l7 19 2.600-7.600L20 11z" fill="#12212b" stroke="#fff" stroke-width="1.500" stroke-linejoin="round"/></svg>';
  document.body.append(p);
  p.showPopover();
  window.__top = () => { p.hidePopover(); p.showPopover(); };
  window.__cur = (x, y) => { p.style.transform = "translate(" + x + "px," + y + "px)"; };
  window.__ring = k => { p.firstChild.style.opacity = k ? 1 - k * .8 : 0; p.firstChild.style.transform = "scale(" + (.3 + k) + ")"; };
})()`;
const onTop = () => js(pointer);

// --- the hand
const box = async part => {
  const b = await js(`(() => { const b = (${part})?.getBoundingClientRect(); return b && { x: b.x, y: b.y, w: b.width, h: b.height }; })()`);
  if (!b) throw new Error(`Not on the page: ${part}`);
  return b;
};
async function glide(x, y, seconds = .7, to = null, dragging = false) {
  const a = { ...cur }, c = { ...cam }, steps = Math.round(seconds * 25);
  for (let k = 1; k <= steps; k++) {
    const e = ease(k / steps), between = (from, till) => from + (till - from) * e;
    cur = { x: between(a.x, x), y: between(a.y, y) };
    if (to) cam = { x: between(c.x, to.x), y: between(c.y, to.y), w: between(c.w, to.w) };
    await mouse("mouseMoved", cur.x, cur.y, dragging ? { button: "left", buttons: 1 } : {});
    await frame();
  }
}
const ring = async () => { for (const k of [.2, .5, .8, 1]) { await js(`__ring(${k})`); await frame(); } await js("__ring(0)"); };
const press = () => mouse("mousePressed", cur.x, cur.y, { button: "left", clickCount: 1, buttons: 1 });
const release = () => mouse("mouseReleased", cur.x, cur.y, { button: "left", clickCount: 1 });
async function tap(part, { s = .7, to = null, at = [.5, .5], then = 350 } = {}) {
  const b = await box(part);
  await glide(b.x + b.w * at[0], b.y + b.h * at[1], s, to);
  await press(); await release(); await ring(); await wait(then); await onTop();
}
const type = async words => { for (const letter of words) { await send("Input.insertText", { text: letter }); await frame(); await frame(); } };

// --- the magazine
async function load(turns, start) {
  await send("Page.navigate", { url: "about:blank" });
  await until("location.href === 'about:blank'");
  await send("Page.navigate", { url: `${SITE}/magazine/${I.pk}/` });
  await until("location.href !== 'about:blank' && document.readyState === 'complete' && document.fonts.status === 'loaded' && !!document.querySelector('#stage .spot')");
  await wait(500);
  for (let k = 0; k < turns; k++) { await js("document.querySelector('.book [data-turn=\"1\"]').click()"); await wait(1100); }
  await wait(400);
  cam = FULL; cur = start;
  await onTop();
}
const undo = () => js("(async () => { const f = document.querySelector('#undoing'); await fetch(f.action, { method: 'POST', body: new FormData(f) }); })()");
const spot = test => `[...document.querySelectorAll('#stage .spot')].find(e => e.offsetWidth && ${test})`;
const button = (root, words) => `[...document.querySelectorAll('${root} button, ${root} a')].find(b => b.offsetWidth && b.textContent.trim() === '${words}')`;

const scenes = {
  async text() {
    await load(2, { x: 640, y: 560 }); await hold(.5);
    await tap(spot("e.dataset.slot === 'headline'"), { s: .9, at: [.3, .5], to: { x: 50, y: 70, w: 860 } }); await hold(.5);
    await js("document.querySelector('#value').select()"); await hold(.4);
    await type("Small under the falls"); await hold(.5);
    await tap(button("#words", "Save"), { then: 100 });
    await until("document.querySelector('#words').hidden"); await wait(900); await hold(.4);
    await glide(560, 620, .6); await hold(1.6);
  },
  async undo() {                                             // what "text" has written
    await load(2, { x: 640, y: 560 }); await hold(.8);
    const b = await box("document.querySelector('#undo')");
    await glide(b.x + b.w / 2, b.y + b.h / 2, 1, { x: 105, y: 0, w: 960 }); await hold(.3);
    await press(); await ring(); await release(); await wait(1800);
    await until("document.readyState === 'complete'"); await onTop(); await hold(.8);
    await glide(700, 520, .7, FULL); await hold(1.8);
  },
  async move() {
    await load(4, { x: 700, y: 380 }); await hold(.5);
    const photo = spot("e.dataset.slot === 'b' && e.classList.contains('photo')"), b = await box(photo);
    await tap(photo, { s: .9, to: { x: 0, y: 120, w: 790 }, at: [.3, .62] });
    await until("document.querySelector('#frame').offsetWidth > 0"); await wait(400); await hold(.6);
    await press(); await glide(cur.x + b.w * .43, cur.y, 1.1, null, true); await release(); await wait(250); await hold(.5);
    const z = await box("document.querySelector('#zoom')");
    await glide(z.x + 9, z.y + z.h / 2, .7); await js("document.querySelector('#zoom').focus()");
    for (let k = 1; k <= 22; k++) {
      cur.x = z.x + 9 + k * 2.2;
      await js(`(() => { const z = document.querySelector('#zoom'); z.value = ${1 + k * .016}; z.dispatchEvent(new Event('input', { bubbles: true })); })()`);
      await frame();
    }
    await hold(.5); await tap(button("#picture", "Save"), { then: 100 });
    await until("document.querySelector('#picture').hidden"); await wait(1100); await hold(.3);
    await glide(560, 560, .6); await hold(1.5); await undo();
  },
  async swap() {
    await load(4, { x: 700, y: 700 }); await hold(.5);
    await tap(spot("e.dataset.slot === 'a' && e.classList.contains('photo')"), { s: .9, to: { x: 40, y: 56, w: 900 } });
    await until("!document.querySelector('#picture').hidden"); await wait(500); await hold(.5);
    await tap(button("#picture", "Replace photo"));
    await until("document.querySelectorAll('#tray img').length > 5"); await wait(900); await onTop();
    const dock = `[...document.querySelectorAll('#tray img')].find(i => i.offsetWidth && i.src.includes('${I.dock}'))`, asset = `(${spot("e.dataset.slot === 'a' && e.classList.contains('photo')")})?.dataset.asset`;
    await js(`(${dock}).scrollIntoView({ block: 'center' })`); await wait(300); await hold(.6);        // the photos do not always lie in the same order
    const before = await js(asset);
    await tap(dock, { s: .9, then: 100 });
    await until(`(${asset} ?? '${before}') !== '${before}'`); await wait(1500); await hold(.4);
    await js(`(${button("#picture", "Cancel")})?.click()`); await wait(400);
    await glide(620, 690, .6, FULL); await hold(1.6); await undo();
  },
  async order() {
    await load(3, { x: 600, y: 600 }); await hold(.5);
    const pages = await js("[...document.querySelectorAll('#spreads li')].map(e => { const b = e.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; })");
    await glide(pages[3][0] - 10, pages[3][1], .9, { x: 420, y: 60, w: 700 });
    await press(); await ring(); await glide(pages[2][0] - 10, pages[2][1] - 34, 1.4, null, true); await hold(.4); await release();
    await wait(1600); await onTop(); await hold(.8);
    await glide(760, 470, .7, FULL); await hold(1.6); await undo();
  },
  async add() {
    await load(1, { x: 640, y: 560 }); await hold(.4);
    await tap("document.querySelector('.edit .unroll')", { s: .9, to: { x: 260, y: 0, w: 860 } }); await hold(.3);
    await tap("document.querySelector('#add')", { s: .5 }); await hold(.5);
    const b = await box("document.querySelector('#adding label[for], #adding .drop, #adding .picker')");
    await glide(b.x + b.w / 2, b.y + Math.min(b.h / 2, 90), .8, { x: 120, y: 40, w: 880 }); await ring();
    const { result: { result: { objectId } } } = await send("Runtime.evaluate", { expression: "document.querySelector('#adding input[type=file]')" });
    await send("DOM.setFileInputFiles", { objectId, files: ["harbour", "cliff", "window"].map(f => `${BOX}/added/${f}.jpg`) });
    await until("!!document.querySelector('#adding textarea')"); await wait(1500); await hold(1);
    await tap("document.querySelector('#adding textarea')"); await type("The harbour at noon"); await hold(.4);
    await tap("document.querySelector('#adding-go')", { then: 0 }); await hold(1.4);
  },
  async again() {
    const field = name => `document.querySelector('#asking [name=${name}]')`, chip = words => `[...document.querySelectorAll('#asking .chips label')].find(l => l.textContent.trim() === '${words}')`;
    await load(3, { x: 640, y: 560 }); await hold(.4);
    await tap("document.querySelector('.edit .unroll')", { s: .9, to: { x: 260, y: 0, w: 860 } }); await hold(.3);
    await tap("document.querySelector('#tell')", { s: .5 }); await hold(.6);
    await js("document.querySelector('#asking form').addEventListener('submit', e => e.preventDefault())");     // nothing is written: the film ends here
    await js(`(${chip("A trip")}).scrollIntoView({ block: 'center' })`); await wait(200);
    await glide(500, 420, .4, { x: 160, y: 60, w: 800 });
    await tap(chip("Friends")); await js(`${field("people_more")}.focus()`);
    await tap(field("people_more"), { at: [.4, .5] }); await type("Anna and Tom");
    await js(`${field("where_and_when_more")}.scrollIntoView({ block: 'center' })`); await wait(300); await hold(.2);
    await tap(field("where_and_when_more"), { at: [.4, .5] }); await type("Iceland, October"); await hold(.3);
    await tap("document.querySelector('#asking .go .primary')", { then: 0 }); await hold(1.2);
  },
  async share() {
    await load(0, { x: 640, y: 560 }); await hold(.4);
    await tap("document.querySelector('.share .unroll')", { s: .9, to: { x: 260, y: 0, w: 860 } }); await hold(.3);
    await tap("document.querySelector('[data-share]')", { s: .5, then: 0 });
    await until("!document.querySelector('#sharing img').hidden && document.querySelector('#sharing img').complete && !document.querySelector('.sharing-ways').inert");
    await js("document.querySelector('.sharing-link input').value = '…/cover/7hQ2mXw'");                       // not the address of this computer
    await wait(500); await onTop(); await hold(.4);
    await glide(720, 420, .8, { x: 120, y: 80, w: 880 }); await hold(.3);
    const w = await box("document.querySelector('[data-to=whatsapp]')");
    await glide(w.x + w.w / 2, w.y + w.h / 2, .6); await hold(.5);
    await tap("document.querySelector('[data-copy]')", { then: 150 }); await hold(1.6);
  },
};

for (const domain of ["Page", "Runtime", "Network"]) await send(`${domain}.enable`);
await send("Network.setCookie", { name: I.cookie, value: I.value, url: SITE });
await send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: 2, mobile: false });
await send("Browser.grantPermissions", { permissions: ["clipboardReadWrite", "clipboardSanitizedWrite"] });
for (const name of NAMES.split(",")) {
  console.log(`Filming "${name}"...`);
  n = 0; folder = `${BOX}/frames/${name}`; fs.mkdirSync(folder, { recursive: true });
  try { await scenes[name](); } catch (e) { console.error(`"${name}" could not be filmed. ${e.message}`); end(1); }
}
end(0);
