import { prove } from "./api.js";

const form = document.querySelector("form.account");
const ready = prove({ nonce: form.dataset.nonce, bits: +form.dataset.bits });
form.addEventListener("submit", async event => { event.preventDefault(); await ready; form.submit(); });
