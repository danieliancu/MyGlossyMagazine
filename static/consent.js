// The choice about cookies, in the black message at the foot of the window. Accept and Reject are equal; nothing is on before a choice.
const body = document.body, asking = body.dataset.consent;
if (asking) {
  if (body.dataset.ask === "1") ask();
  document.addEventListener("click", e => { if (e.target.closest("[data-cookie-choices]")) { e.preventDefault(); ask(); } });
}

function ask() {
  if (document.getElementById("consent")) return;
  const toast = Object.assign(document.createElement("div"), { className: "toast stay consent", id: "consent" });
  const words = Object.assign(document.createElement("p"), { textContent: "We use cookies to analyse site traffic and to measure our advertising. Non-essential cookies are only set if you accept them. " });
  words.append(Object.assign(document.createElement("a"), { href: body.dataset.cookies, textContent: "Cookie policy" }));
  const row = Object.assign(document.createElement("div"), { className: "row" });
  const button = (text, analytics, marketing) => {
    const b = Object.assign(document.createElement("button"), { type: "button", textContent: text });
    b.addEventListener("click", () => choose(analytics, marketing));
    return b;
  };
  row.append(button("Accept all", 1, 1), button("Reject all", 0, 0), button("Measuring only", 1, 0));
  toast.append(words, row);
  document.getElementById("toasts").append(toast);
}

async function choose(analytics, marketing) {
  const form = new FormData();
  form.append("analytics", analytics); form.append("marketing", marketing);
  form.append("query", location.search.slice(1)); form.append("referrer", document.referrer);
  const token = body.dataset.token || "";
  try {
    await fetch(asking, { method: "POST", body: form, headers: { "X-CSRFToken": token }, credentials: "same-origin" });
  } finally {
    document.getElementById("consent")?.remove();
    if (analytics || marketing) location.reload();          // the tags this page may have come with the page itself
  }
}
