// The magazine ready: it takes the place of this page in the history, so that Back leads to the page before, not to "Making".
document.body.addEventListener("htmx:afterRequest", e => {
  const go = e.detail.xhr?.getResponseHeader("X-Ready");
  if (go) location.replace(go);
});
// Back to this page as the browser kept it: asked again, it opens the magazine if it is ready, or shows how far it is.
addEventListener("pageshow", e => { if (e.persisted) location.reload(); });
