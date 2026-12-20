// "You're in good hands" on the first page, on a wide screen: a menu of what we do and what one can change, and beside it the
// chosen step in motion: photos that fly to their places, questions that are answered, or a film of the editor. A phone keeps the pictures and loads none of this.
const wide = matchMedia("(min-width: 801px)"), still = matchMedia("(prefers-reduced-motion: reduce)");
const ease = "cubic-bezier(.45,0,.2,1)";

/** The round button that stops and starts what moves in "place". */
function hush(place, changed = () => {}) {
  const button = document.createElement("button");
  button.type = "button"; button.className = "hush";
  button.setAttribute("aria-label", "Pause the animation"); button.setAttribute("aria-pressed", "false");
  button.innerHTML = '<svg class="stop" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 2h3.500v12H3zM9.500 2H13v12H9.500z"/></svg><svg class="go" viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2l10 6-10 6z"/></svg>';
  button.addEventListener("click", () => { button.setAttribute("aria-pressed", button.getAttribute("aria-pressed") !== "true"); changed(); });
  place.append(button);
  return () => button.getAttribute("aria-pressed") === "true";
}

// --- two steps are played here instead of filmed. Each gets the stage to draw on and "rest", which waits only while it is
// watched; it ends by itself when another step is chosen.
const scenes = { flight, telling };
const OVER = Symbol("over");
async function play(figure, quiet, over) {
  const pause = ms => new Promise(done => setTimeout(done, ms));
  const rest = async ms => {
    for (let left = ms; left > 0 || quiet();) {
      if (over()) throw OVER;
      const step = quiet() ? 150 : Math.min(left, 150);
      await pause(step);
      if (!quiet()) left -= step;
    }
    if (over()) throw OVER;
  };
  try {
    await rest(1);                                           // the picture stands until somebody looks
    figure.querySelector(".stage")?.remove();
    const stage = Object.assign(document.createElement("div"), { className: "stage" });
    stage.setAttribute("aria-hidden", "true");
    figure.append(stage); figure.classList.add("astir");
    const once = scenes[figure.dataset.scene](stage, figure);
    for (;;) await once(rest);
  } catch (end) { if (end !== OVER) throw end; }
}

/** Loose photos above, a double page with five empty places under them. */
function flight(stage, figure) {
  const from = figure.querySelector("img").src, at = name => new URL(`${name}.webp`, from).href;
  stage.classList.add("flight");
  const add = (name, kind) => { const i = new Image(); i.alt = ""; i.src = at(name); i.className = kind; stage.append(i); return i; };
  const spread = [15, 25, 70, 69.3];                          // left, top, width, height in % of the stage
  const slots = { a: [0, 0, 49.524, 47.808], b: [0, 49.16, 24.284, 50.838], c: [25.239, 49.16, 24.284, 50.838], d: [50.474, 0, 49.524, 65.319], e: [50.474, 66.668, 28.094, 33.33] };
  const order = ["loose-12", "fly-d", "fly-b", "loose-02", "fly-a", "fly-e", "loose-03", "fly-c"];
  const box = (left, top, width, height) => ({ left: `${left}%`, top: `${top}%`, width: `${width}%`, height: `${height}%` });
  Object.assign(add("spread", "folio").style, box(...spread));
  const flying = {};
  order.forEach((name, i) => {
    const home = box(4.2 + i * 11.6, 5, 10.4, 14.56), photo = add(name, "loose");
    Object.assign(photo.style, home);
    if (!name.startsWith("fly-")) return;
    const key = name.slice(4), [x, y, w, h] = slots[key], twin = add(name, "flying");
    const goal = box(spread[0] + x * spread[2] / 100, spread[1] + y * spread[3] / 100, w * spread[2] / 100, h * spread[3] / 100);
    Object.assign(twin.style, home); twin.hidden = true;
    flying[key] = { photo, twin, home, goal };
  });
  return async rest => {
    await rest(800);
    for (const key of ["a", "d", "c", "b", "e"]) {
      const { photo, twin, home, goal } = flying[key];
      twin.hidden = false; twin.classList.add("aloft"); photo.classList.add("gone");
      await twin.animate([home, goal], { duration: 1100, easing: ease }).finished;
      Object.assign(twin.style, goal); twin.classList.remove("aloft");
      await rest(260);
    }
    await rest(3200);
    const all = Object.values(flying);
    await Promise.all(all.map(({ twin }) => twin.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 500 }).finished.then(() => { twin.hidden = true; })));
    for (const { photo, twin, home } of all) { photo.classList.remove("gone"); Object.assign(twin.style, home); }
  };
}

/** The questions before the story, answered one after another, and what is written from the answers. */
function telling(stage, figure) {
  stage.append(figure.querySelector("template").content.cloneNode(true));
  stage.insertAdjacentHTML("beforeend", '<svg class="pointer" viewBox="0 0 24 24"><path d="M3 2l7 19 2.600-7.600L20 11z" fill="#12212b" stroke="#fff" stroke-width="1.500" stroke-linejoin="round"/></svg>');
  const sheet = stage.querySelector(".told"), written = stage.querySelector(".retold"), pointer = stage.querySelector(".pointer");
  const answers = [
    ["occasion", ["A celebration"], "Emma’s 40th birthday"], ["people", ["Family"], "Anna, Tom and our dog Max"],
    ["where_and_when", [], "Cornwall, July 2026"], ["must_tell", [], "The cake slid off the table"], ["mood", ["Funny"], ""]];
  const point = (x, y) => { pointer.style.transform = `translate(${x}px, ${y}px)`; };
  const pointAt = (part, across) => {
    const a = stage.getBoundingClientRect(), b = part.getBoundingClientRect();
    point(b.left - a.left + b.width * across, b.top - a.top + b.height * .55);
  };
  point(stage.clientWidth * .6, stage.clientHeight * .7);
  return async rest => {
    sheet.scrollTop = 0; written.classList.remove("on"); pointer.style.opacity = 1;
    sheet.querySelectorAll(".picked").forEach(one => one.classList.remove("picked"));
    sheet.querySelectorAll(".line").forEach(line => { line.textContent = ""; });
    await rest(700);
    for (const [id, picks, words] of answers) {
      const ask = sheet.querySelector(`[data-ask="${id}"]`), line = ask?.querySelector(".line");
      if (!ask) continue;
      sheet.scrollTo({ top: ask.offsetTop - 70, behavior: "smooth" });
      await rest(600);
      for (const pick of ask.querySelectorAll(".picks span")) {
        if (!picks.includes(pick.textContent)) continue;
        pointAt(pick, .6); await rest(700);
        pick.classList.add("picked", "pressed"); await rest(160); pick.classList.remove("pressed"); await rest(300);
      }
      if (!line || !words) continue;
      pointAt(line, .55); await rest(650);
      line.classList.add("typing"); await rest(250);
      for (const letter of words) { line.textContent += letter; await rest(48); }
      await rest(450); line.classList.remove("typing");
    }
    await rest(800);
    pointer.style.opacity = 0; written.classList.add("on");
    await rest(5500);
  };
}

// --- what one can change: a menu at the left, the film of it at the right
const ways = document.querySelector(".alter"), films = [...ways.children].filter(li => li.querySelector("figure"));
let chosen = films[0], inView = false, turn = 0;
function choose(li) {
  chosen = li;
  for (const one of films) { const on = one === li; one.classList.toggle("on", on); one.querySelector(".way h4 button")?.setAttribute("aria-pressed", on); }
  run(true);
}
function run(again = false) {
  for (const li of films) if (li !== chosen || !wide.matches) li.querySelector("video")?.pause();
  if (again) turn += 1;                                      // what was played before ends
  if (!wide.matches) return;
  const figure = chosen.querySelector("figure");
  if (!figure.paused) {
    if (!inView) return;
    figure.paused = hush(figure, () => run());
    if (still.matches) figure.querySelector(".hush").click();              // it waits to be asked
    again = true;
  }
  if (figure.dataset.scene) {
    if (figure.turn === turn) return;
    const mine = figure.turn = turn;
    play(figure, () => figure.paused() || !inView || document.hidden, () => turn !== mine || !wide.matches);
    return;
  }
  let film = figure.querySelector("video");
  if (!film) {
    film = Object.assign(document.createElement("video"), { muted: true, loop: true, playsInline: true, preload: "none", src: figure.dataset.film, hidden: true });
    film.setAttribute("aria-hidden", "true"); film.tabIndex = -1;
    film.addEventListener("playing", () => { film.hidden = false; }, { once: true });
    figure.append(film);
  }
  if (again && film.readyState) film.currentTime = 0;
  if (inView && !figure.paused() && !document.hidden) film.play().catch(() => {}); else film.pause();
}
function arrange() {
  ways.style.setProperty("--rows", ways.children.length);      // the rows of the menu, which share the height of the film
  ways.classList.toggle("astir", wide.matches);
  for (const li of films) {
    const head = li.querySelector(".way h4"), name = head.textContent;
    if (wide.matches === !!head.firstElementChild) continue;
    head.textContent = wide.matches ? "" : name;                           // a button only where there is something to choose
    if (wide.matches) head.append(Object.assign(document.createElement("button"), { type: "button", textContent: name }));
  }
  choose(chosen);
}
ways.addEventListener("click", e => {
  const li = e.target.closest(".way")?.parentElement;
  if (li && wide.matches) choose(li);
});
new IntersectionObserver(([{ isIntersecting }]) => { inView = isIntersecting; run(); }, { threshold: .3 }).observe(ways);
document.addEventListener("visibilitychange", () => run());

wide.addEventListener("change", arrange);
arrange();
