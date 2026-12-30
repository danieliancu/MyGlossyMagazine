// Share your magazine: the link is made when the dialog is opened, and the buttons lead to the networks (apps/magazines/sharing.py).
import { post } from "./api.js";

const dialog = document.getElementById("sharing"), $ = what => dialog.querySelector(what);
const ways = $(".sharing-ways"), image = $("img"), link = $("input"), error = $(".problem"), native = $("[data-native]"), copy = $("[data-copy]");
let file = null, told = null, asked = 0;

document.addEventListener("click", async e => {
  const opener = e.target.closest("[data-share]");
  if (!opener) return;
  const mine = ++asked;
  dialog.dataset.about = opener.dataset.share;   // in the account there are several magazines
  image.hidden = true;
  error.textContent = "";
  ways.inert = true;                             // nothing leads anywhere yet
  dialog.setAttribute("aria-busy", "true");
  dialog.showModal();
  const reply = await post(dialog.dataset.about);
  if (mine !== asked) return;
  dialog.removeAttribute("aria-busy");
  if (!reply.ok) { error.textContent = reply.error; return; }
  told = reply.data;
  for (const [name, href] of Object.entries(told.to)) $(`[data-to=${name}]`).href = href;
  link.value = told.address;
  const save = $("[data-save]");
  save.href = told.picture;
  save.download = `${told.title}.jpg`;
  ways.inert = false;
  image.alt = `The cover of ${told.title}`;
  if (image.getAttribute("src") === told.picture) image.hidden = false; else image.src = told.picture;
  // A phone can hand the picture itself to any app, Instagram too. It has to be here before the button is pressed.
  file = null;
  native.hidden = true;
  try {
    const answer = await fetch(told.picture);
    const ready = answer.ok && new File([await answer.blob()], save.download, { type: "image/jpeg" });
    if (mine === asked && ready && navigator.canShare?.({ files: [ready] })) { file = ready; native.hidden = false; }
  } catch { /* the other ways are still there */ }
});
image.addEventListener("load", () => { image.hidden = false; });

native.addEventListener("click", () => navigator.share({ files: [file], title: told.title, text: `${told.text}: ${told.address}` }).catch(e => {
  if (e.name !== "AbortError") error.textContent = "This device could not share the picture. Save it and post it in the app.";
}));

copy.addEventListener("click", async () => {
  try { await navigator.clipboard.writeText(link.value); } catch { link.select(); error.textContent = "Press Ctrl+C to copy the link."; return; }
  copy.textContent = "Copied";
  setTimeout(() => { copy.textContent = "Copy link"; }, 2000);
});
link.addEventListener("focus", () => link.select());

$("[data-stop]").addEventListener("click", async () => {
  const reply = await post(dialog.dataset.about, { stop: "1" });
  if (!reply.ok) { error.textContent = reply.error; return; }
  dialog.close();
  const toast = document.createElement("div"), words = document.createElement("p");
  toast.className = "toast";
  words.textContent = "The link is turned off, so nobody can open it any more. If you share the magazine again, you get a new link.";
  toast.append(words);
  document.getElementById("toasts").append(toast);
});

$(".shut").addEventListener("click", () => dialog.close());
dialog.addEventListener("click", e => { if (e.target === dialog) dialog.close(); });
dialog.addEventListener("close", () => { asked++; });
