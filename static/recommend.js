// Recommend Chique: the address to copy, or on a phone handed to any app.
const address = document.getElementById("address"), said = document.getElementById("said"), hand = document.getElementById("hand");
const words = { title: "Chique Magazine", text: "Turn your photos into a real magazine.", url: address.value };

document.getElementById("copy").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText(address.value); said.textContent = "Copied."; }
  catch { address.select(); said.textContent = "Selected: copy it with your keyboard."; }
});
if (navigator.share) {
  hand.hidden = false;
  hand.addEventListener("click", () => navigator.share(words).catch(() => {}));
}
