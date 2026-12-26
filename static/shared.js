import { Flip } from "./flip.js";

// The magazine behind a shared link, to leaf through from its cover: the arrows beneath it, a swipe or the arrow keys.
const stage = document.querySelector(".shared .open");
if (stage) {
  const pages = stage.dataset.pages.split(" "), turns = document.querySelector(".shared .turns");
  const flip = new Flip(stage, pages, (shown, first, last) => {
    stage.setAttribute("aria-label", `${shown.length > 1 ? `Pages ${shown[0]}-${shown[1]}` : `Page ${shown[0]}`} of ${pages.length}`);
    turns.querySelector("[data-turn='-1']").disabled = first;
    turns.querySelector("[data-turn='1']").disabled = last;
  });
  flip.show(0);
  turns.addEventListener("click", e => { const way = e.target.closest("[data-turn]"); if (way) flip.turn(+way.dataset.turn); });
  addEventListener("keydown", e => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (step) { e.preventDefault(); flip.turn(step); }
  });
}
