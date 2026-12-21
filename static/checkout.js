// Postcode first: the printer is asked whether it delivers there before the rest of the address is asked for.
// Without this script the whole form is there and is checked when it is sent, as before.
import { wait } from "./wait.js";

const form = document.querySelector("form[data-check]"), code = form.elements.postcode, check = document.getElementById("check");
const rest = [...form.querySelectorAll(":scope > p:not(.postcode), :scope > .row")];
let good = "";

function show(open) { rest.forEach(p => { p.hidden = !open; }); noting(); }
function say(text, pdf) {
  document.getElementById("postcode-said")?.remove();
  if (!text) return;
  const toast = Object.assign(document.createElement("div"), { className: "toast stay", id: "postcode-said" }), words = document.createElement("p");
  words.textContent = text;
  if (pdf) words.append(" ", Object.assign(document.createElement("a"), { href: pdf, textContent: "Get the PDF instead" }));
  const shut = Object.assign(document.createElement("button"), { type: "button", className: "shut", title: "Close", ariaLabel: "Close", textContent: "×" });
  toast.append(words, shut);
  document.getElementById("toasts").append(toast);
}

async function ask() {
  const wanted = code.value.trim();
  if (!wanted) { code.focus(); return; }
  check.disabled = true;
  try {
    const reply = await wait(fetch(`${form.dataset.check}?postcode=${encodeURIComponent(wanted)}&copies=${form.elements.copies?.value || 1}`, { headers: { Accept: "application/json" } }));
    const answer = await reply.json();
    if (answer.ok) {
      good = code.value = answer.postcode;
      say("");
      show(true);
      form.elements.name?.focus();
    } else {
      show(false);
      say(answer.said, answer.pdf);
    }
  } catch {
    say("We cannot confirm delivery to this postcode just now. Nothing was charged. Try again in a few minutes, or take the PDF.", form.querySelector(".row a")?.href);
  } finally { check.disabled = false; }
}

const gift = form.elements.gift, note = form.querySelector("p.gift_note");
function noting() { if (note) note.hidden = !gift.checked || gift.closest("p").hidden; }
gift?.addEventListener("change", noting);
noting();

if (!form.querySelector(".wrong") && !document.getElementById("postcode-said")) {     // the page came back with something to fix: all of it stays
  check.hidden = false;
  show(false);
  check.addEventListener("click", ask);
  code.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); ask(); } });
  code.addEventListener("input", () => { if (good && code.value.trim().toUpperCase().replace(/\s+/g, " ") !== good) { good = ""; show(false); } });
}
