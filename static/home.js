const deleting = document.getElementById("deleting");

document.addEventListener("click", event => {
  const bin = event.target.closest("[data-delete]");
  if (!bin) return;
  deleting.querySelector("form").action = bin.dataset.delete;
  document.getElementById("deleting-title").textContent = `Delete “${bin.dataset.title}”?`;
  deleting.showModal();
});
document.getElementById("keep")?.addEventListener("click", () => deleting.close());
