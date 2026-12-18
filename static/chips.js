// Answers to tap. A second tap takes a choice back; "Just me" rules the others out, those go together.
export const chips = root => root.addEventListener("change", e => {
  if (e.target.type !== "checkbox" || !e.target.checked) return;
  const group = e.target.closest(".chips"), alone = group?.dataset.alone;
  group?.querySelectorAll("input").forEach(i => { if (i !== e.target && (!alone || [i.value, e.target.value].includes(alone))) i.checked = false; });
});
