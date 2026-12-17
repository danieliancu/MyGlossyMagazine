const form = document.getElementById("choose"), limit = +form.dataset.limit;
const boxes = [...form.querySelectorAll("input[name=photo]")], count = document.getElementById("count");
const update = () => {
  const n = boxes.filter(b => b.checked).length;
  boxes.forEach(b => { b.disabled = !b.checked && n >= limit; });
  count.textContent = `${n} of ${limit} chosen.${n >= limit ? " Untick a photo to choose another one instead." : ""}`;
};
form.addEventListener("change", update);
update();
