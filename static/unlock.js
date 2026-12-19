// Another country may have other ways to get the magazine: the page comes back with them.
const country = document.getElementById("country");
country?.addEventListener("change", () => country.form.requestSubmit());
