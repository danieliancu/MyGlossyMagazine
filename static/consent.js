// The choice about cookies, in the black message at the foot of the window. Accept and Reject are equal; no service outside is on before a choice.
const body = document.body, asking = body.dataset.consent;
if (asking) {
  if (body.dataset.ask === "1") ask();
  document.addEventListener("click", e => { if (e.target.closest("[data-cookie-choices]")) { e.preventDefault(); ask(); } });
}

function ask() {
  if (document.getElementById("consent")) return;
  const toast = Object.assign(document.createElement("div"), { className: "toast stay consent", id: "consent" });
  const said = (className, textContent) => Object.assign(document.createElement("span"), { className, textContent });
  const words = document.createElement("p");
  words.append(said("full", "We use cookies to analyse site traffic and to measure our advertising. Non-essential cookies are only set if you accept them. Whatever you choose, we count visits ourselves and share that with nobody. "),
    said("brief", "We use cookies for site statistics and advertising only if you accept. We also count visits ourselves, shared with nobody. "));      // a phone has little room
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

// What the services set in this browser, by the start of its name: taken away when their choice is withdrawn
const SET = { analytics: /^(_ga|_gid|_gat|_clck|_clsk)/, marketing: /^(_gcl|_fbp|_fbc|_pin|_derived_epik|_ttp|_tt_|_tta|ttcsid)/ };

function forget(kind) {
  const parts = location.hostname.split("."), places = ["", ...parts.map((_, i) => `; domain=.${parts.slice(i).join(".")}`)];
  for (const name of document.cookie.split("; ").map(c => c.split("=")[0]).filter(n => SET[kind].test(n)))
    for (const place of places) document.cookie = `${name}=; path=/; max-age=0${place}`;
}

async function choose(analytics, marketing) {
  window.gtag?.("consent", "update", { analytics_storage: analytics ? "granted" : "denied", ...(!marketing && { ad_storage: "denied", ad_user_data: "denied" }) });
  const form = new FormData();
  form.append("analytics", analytics); form.append("marketing", marketing);
  form.append("query", location.search.slice(1)); form.append("referrer", document.referrer);
  const token = body.dataset.token || "";
  try {
    await fetch(asking, { method: "POST", body: form, headers: { "X-CSRFToken": token }, credentials: "same-origin" });
  } finally {
    document.getElementById("consent")?.remove();
    if (!analytics) forget("analytics");
    if (!marketing) forget("marketing");
    // the tags come with the page itself: those accepted now are missing, those withdrawn are still at work here
    if (analytics || marketing || window.dataLayer || window.clarity || window.fbq || window.pintrk || window.ttq) location.reload();
  }
}
