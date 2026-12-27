// A wait of more than a second: a spinner in front of the page, centred, that holds the page until the wait is over.
// Shorter waits show nothing. Waits that overlap share one spinner; it goes when the last of them is over.
const LATER = 1000, LONGEST = 30000;    // ms: before it is shown; after this it goes in any case (a download that kept the page)

let holder, count = 0, coming, gone;

function spinner() {
  if (!holder) {
    holder = Object.assign(document.createElement("div"), { className: "waiting", hidden: true });
    holder.setAttribute("role", "status");
    holder.setAttribute("aria-live", "polite");
    holder.innerHTML = '<div class="waiting-card"><span class="waiting-ring" aria-hidden="true"></span><span class="waiting-words">Loading</span></div>';
    document.body.append(holder);
  }
  return holder;
}

export function begin() {
  if (count++ === 0) {
    clearTimeout(coming);
    coming = setTimeout(() => { spinner().hidden = false; }, LATER);
  }
  clearTimeout(gone);
  gone = setTimeout(over, LONGEST);
}

export function end() {
  if (count > 0 && --count === 0) over();
}

let held = 0;          // waits that keep the spinner however long they take (hold)

export function over() {
  count = 0;
  clearTimeout(coming);
  clearTimeout(gone);
  if (holder && !held) holder.hidden = true;
}

// The spinner at once, with these words, for as long as the promise takes, even past LONGEST: a change that is shown only
// once it is whole (another layout, its new words written), so nothing half made is ever seen.
export async function hold(promise, words = "Loading") {
  const card = spinner();
  held++;
  card.querySelector(".waiting-words").textContent = words;
  card.hidden = false;
  try { return await promise; } finally {
    if (--held === 0) { card.querySelector(".waiting-words").textContent = "Loading"; if (!count) card.hidden = true; }
  }
}

// The spinner for as long as the promise is not settled; gives back what it gives.
export async function wait(promise) {
  begin();
  try { return await promise; } finally { end(); }
}

// Back to a page kept by the browser: nothing is being waited for there.
addEventListener("pageshow", over);
