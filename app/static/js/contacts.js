/* My contacts: delete with confirmation. */
(() => {
  "use strict";
  const { api, toast, $, $$ } = window.Avtive;
  $$("[data-delete]").forEach((btn) => btn.addEventListener("click", async () => {
    const card = btn.closest("[data-contact]");
    const name = card.querySelector("strong")?.textContent || "this contact";
    if (!window.confirm(`Delete ${name}? This can't be undone.`)) return;
    btn.disabled = true;
    try {
      await api(`/api/contacts/${btn.dataset.delete}`, { method: "DELETE" });
      card.classList.add("is-removing");
      setTimeout(() => {
        card.remove();
        if (!$$("[data-contact]").length) {
          $("[data-contacts-empty]").hidden = false;
          $("[data-contact-grid]")?.remove();
        }
      }, 300);
      toast("Contact deleted.");
    } catch (err) { toast(err.message); btn.disabled = false; }
  }));
})();
