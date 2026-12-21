import { wait } from "./wait.js";
// The list of own magazines, on the first page and in the account: taking one off it.
const deleting = document.getElementById("deleting");

document.addEventListener("click", event => {
  const bin = event.target.closest("[data-delete]");
  if (!bin) return;
  deleting.querySelector("form").action = bin.dataset.delete;
  document.getElementById("deleting-title").textContent = `Delete “${bin.dataset.title}”?`;
  const folder = "folder" in bin.dataset;
  document.getElementById("for-good").hidden = folder;
  document.getElementById("off-list").hidden = !folder;
  deleting.querySelector(".danger").textContent = folder ? "Take off the list" : "Delete";
  deleting.showModal();
});
document.getElementById("keep")?.addEventListener("click", () => deleting.close());
// Only the list changes: the page stays where it is. Without an answer the form is sent the ordinary way.
deleting?.querySelector("form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.target, go = form.querySelector(".danger");
  go.disabled = true;
  try {
    const reply = await wait(fetch(form.action, { method: "POST", body: new FormData(form) }));
    if (!reply.ok) throw new Error(reply.status);
    const page = new DOMParser().parseFromString(await reply.text(), "text/html"), list = page.getElementById("magazines");
    const fresh = document.adoptNode(list);
    document.getElementById("magazines").replaceWith(fresh);
    for (const place of [".bar > .mine", ".menu > .mine"]) document.querySelector(place)?.replaceWith(document.adoptNode(page.querySelector(place)));      // not in the account
    const pill = document.querySelector(".mine .count");       // the number in the footer goes with the list too
    if (pill) document.querySelectorAll(".mine .count").forEach(old => old.replaceWith(pill.cloneNode(true)));
    window.htmx?.process(fresh);
    deleting.close();
    document.getElementById("toasts").replaceChildren(...page.querySelectorAll(".toast"));
  } catch { form.submit(); } finally { go.disabled = false; }
});
