import { upload } from "./api.js";

// Sends the photos of one magazine. When some do not arrive, the black message names them, and the person decides: send
// those again, or go on without them. What has arrived is not sent twice.
export class Sending {
  constructor(url, place) { Object.assign(this, { url, place, sent: new Map() }); }       // place: where the message appears
  get count() { return this.sent.size; }
  stop() { this.stopped = true; this.place.querySelector("#unsent .shut")?.click(); }        // the person left: what was sent stays, no more goes


  // True when the magazine can be made, false when the person wants to look at the photos first. `least`: how many must arrive.
  async send(files, least, progress) {
    this.place.querySelector("#unsent")?.remove();
    this.stopped = false;
    let waiting = files.filter(f => !this.sent.has(f.file) || f.cover && !this.sent.get(f.file));
    const refused = [];
    while (waiting.length) {
      const tried = new Set();
      const failed = await upload(this.url, waiting, progress, () => this.stopped, item => tried.add(item));
      const lost = new Set(failed.map(f => f.item));
      waiting.filter(f => tried.has(f) && !lost.has(f)).forEach(f => this.sent.set(f.file, f.cover));
      if (this.stopped) return false;
      refused.push(...failed.filter(f => f.final));
      const again = failed.filter(f => !f.final);
      if (!failed.length && !refused.length) return true;
      const answer = await this.ask(refused, again, files.filter(f => this.sent.has(f.file)).length >= least, files.length, least);
      if (answer !== "again") return answer === "go";
      waiting = again.map(f => f.item);
    }
    return true;
  }

  ask(refused, again, enough, all, least) {
    const lost = [...refused, ...again], reasons = new Map();
    for (const f of lost) reasons.set(f.error, [...reasons.get(f.error) ?? [], f.item.file.name]);
    const make = (tag, fields) => Object.assign(document.createElement(tag), fields);
    const note = make("div", { className: "toast stay", id: "unsent" }), body = make("div", {}), list = make("ul", {}), ways = make("p", { className: "ways" });
    note.setAttribute("role", "alertdialog");
    note.setAttribute("aria-label", "Photos that were not uploaded");
    body.append(make("p", { textContent: `${lost.length} of ${all} photos ${lost.length === 1 ? "was" : "were"} not uploaded.` }));
    for (const [error, names] of reasons) list.append(make("li", { textContent: `${error} ${names.join(", ")}` }));
    body.append(list);
    if (!enough) body.append(make("p", { textContent: `${least === 1 ? "At least one photo has" : `At least ${least} photos have`} to arrive.${again.length ? "" : " Please choose others."}` }));
    return new Promise(done => {
      const end = answer => { note.remove(); done(answer); };
      const button = (text, answer) => { const b = make("button", { type: "button", textContent: text }); b.addEventListener("click", () => end(answer)); ways.append(b); };
      if (again.length) button("Try again", "again");
      if (enough) button("Continue without them", "go");
      if (ways.children.length) body.append(ways);
      const shut = make("button", { type: "button", className: "shut", title: "Close", ariaLabel: "Close", textContent: "×" });
      shut.addEventListener("click", () => end("stop"));
      note.append(body, shut);
      this.place.append(note);
      (ways.querySelector("button") ?? shut).focus({ preventScroll: true });
    });
  }
}
