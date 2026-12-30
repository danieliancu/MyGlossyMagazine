import { Flip } from "./flip.js";

// Looking inside a magazine on the first page; from there the way leads on to the magazine's own page.
// Back on the phone closes the window instead of leaving the page: an open window is a step of its own in the history.
const looks = {};
if (history.state?.look) history.back();                       // the page was loaded again, with no window open
addEventListener("popstate", e => {
  const open = document.querySelector(".look[open]"), next = e.state?.look;
  if (open && open.id !== next) open.close();
  if (next && !open) document.getElementById(next)?.showModal();      // Forward opens it again
});
document.addEventListener("click", e => {
  const opener = e.target.closest("[data-look]");
  if (!opener || e.ctrlKey || e.metaKey || e.shiftKey) return;   // a new tab shows the page of its own
  e.preventDefault();
  looks[opener.dataset.look](opener);
});
document.querySelectorAll(".look").forEach(look => {
  const stage = look.querySelector(".open"), pages = stage.dataset.pages.split(" "), general = [...pages];
  const title = look.querySelector("header b"), template = title.textContent;
  const flip = new Flip(stage, pages, (shown, first, last) => {
    stage.setAttribute("aria-label", `${shown.length > 1 ? `Pages ${shown[0]}-${shown[1]}` : `Page ${shown[0]}`} of ${pages.length}`);   // said, not shown
    look.querySelector("[data-turn='-1']").disabled = first;
    look.querySelector("[data-turn='1']").disabled = last;
  });
  looks[look.id.slice(5)] = opener => {
    title.textContent = opener.dataset.name ? `${opener.dataset.name} · Example magazine` : template;    // the look's name, and that it is an example
    flip.finish?.();
    const front = opener.querySelector("img").src, slug = opener.dataset.slug ?? front.match(/([^/]+)\.webp/)?.[1] ?? "";
    pages.splice(0, pages.length, ...(opener.dataset.pages ? opener.dataset.pages.split(" ") : general));     // a look's own example, or the design's
    pages[0] = front;                                          // the cover that was clicked
    const link = look.querySelector("a.primary"), to = new URL(link.href);      // what is made starts with the same cover
    to.searchParams.set("look", slug);
    link.href = to;
    link.hidden = "soon" in opener.dataset; look.querySelector(".soon").hidden = !link.hidden;      // it cannot be begun yet
    look.querySelectorAll(".what").forEach(way => {            // the page that tells more about it
      way.href = look.dataset.page.replace("this-one", slug);
      way.querySelector("span").textContent = ` the ${opener.dataset.name} magazine`;
    });
    flip.show(0); look.showModal();
    history.pushState({ look: look.id }, "");
  };
  look.addEventListener("click", e => {
    if (e.target.dataset.turn) flip.turn(+e.target.dataset.turn);
    if (e.target === look || "close" in e.target.dataset) look.close();
  });
  look.addEventListener("close", () => { if (history.state?.look) history.back(); });
  look.addEventListener("keydown", e => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (step) { e.preventDefault(); flip.turn(step); }
  });
});
