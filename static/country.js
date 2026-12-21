// The country: guessed from the time zone of the device until the visitor has chosen one. The time zone itself is not sent anywhere.
// In the checkout another country may have other ways to get the magazine, so the page comes back with them.
const select = document.querySelector("select[name=country]"), instant = "instant" in select.dataset;
if (instant) select.addEventListener("change", () => select.form.requestSubmit());
if (select.dataset.guess) guess();

async function guess() {
  try {
    const zones = await (await fetch(select.dataset.guess)).json(), code = zones[Intl.DateTimeFormat().resolvedOptions().timeZone];
    if (!code || select.value || ![...select.options].some(o => o.value === code)) return;     // chosen by hand in the meantime
    if (instant) { location.replace(`?country=${code}&guess=1`); return; }   // shown, not chosen: kept only when the visitor goes on with it
    select.value = code;
  } catch { /* it can still be chosen */ }
}
