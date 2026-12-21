/* Card Scanner page: upload -> OCR -> review -> save / vCard. */
(() => {
  "use strict";
  const { api, toast, download, $, $$ } = window.Avtive;
  const dz = $("[data-dropzone]"), empty = $("[data-dz-empty]"), preview = $("[data-dz-preview]");
  const img = $("[data-preview-img]"), overlay = $("[data-scan-overlay]"), resetBtn = $("[data-reset]");
  const resultsEmpty = $("[data-results-empty]"), form = $("[data-results-form]");
  const MAX_BYTES = 8 * 1024 * 1024, TYPES = ["image/jpeg", "image/png", "image/webp"];
  const FIELDS = ["full_name", "job_title", "company", "email", "mobile", "phone", "website", "linkedin", "address"];
  let lastScan = null, busy = false, objectUrl = null;

  function setStep(n) {
    $$("[data-stepper] li").forEach((li) => {
      const s = Number(li.dataset.step);
      li.classList.toggle("is-active", s === n);
      li.classList.toggle("is-done", s < n);
      if (s === n) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
    });
  }

  function showPreview(blob) {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = URL.createObjectURL(blob);
    img.src = objectUrl;
    empty.hidden = true; preview.hidden = false; resetBtn.hidden = false;
  }

  function reset() {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = null; img.removeAttribute("src");
    empty.hidden = false; preview.hidden = true; overlay.hidden = true; resetBtn.hidden = true;
    form.hidden = true; resultsEmpty.hidden = false; form.reset(); lastScan = null;
    $$("input[type=file]").forEach((i) => { i.value = ""; });
    setStep(1);
  }

  async function scan(file, name = "card.jpg") {
    if (busy) return;
    if (!TYPES.includes(file.type) && !/\.(jpe?g|png|webp)$/i.test(name)) { toast("Please choose a JPG, PNG or WEBP photo."); return; }
    if (file.size > MAX_BYTES) { toast("That photo is larger than 8 MB. Please choose a smaller one."); return; }
    busy = true;
    showPreview(file); overlay.hidden = false; setStep(2);
    const fd = new FormData();
    fd.append("image", file, name);
    try {
      const data = await api("/api/ocr/scan", { form: fd });
      lastScan = data;
      fill(data); setStep(3);
      form.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      toast(err.message); setStep(1);
    } finally { overlay.hidden = true; busy = false; }
  }

  function confBadge(c, hasValue) {
    if (!hasValue) return ["none", "Not found"];
    if (c >= 0.8) return ["high", "High confidence"];
    if (c >= 0.55) return ["mid", "Please check"];
    return ["low", "Low confidence"];
  }

  function fill(data) {
    resultsEmpty.hidden = true; form.hidden = false;
    FIELDS.forEach((key) => {
      const f = data.fields[key] || { value: "", confidence: 0 };
      const wrap = $(`[data-field="${key}"]`, form), input = form.elements[key];
      input.value = f.value || "";
      const [cls, label] = confBadge(f.confidence, !!f.value);
      const badge = $("[data-conf]", wrap);
      badge.className = `conf ${cls}`; badge.textContent = label;
      wrap.classList.toggle("is-empty", !f.value);
      wrap.classList.toggle("is-low", !!f.value && f.confidence < 0.55);
    });
    form.elements.notes.value = "";
    const q = Math.round(data.ocr_confidence || 0);
    $("[data-meter]").style.width = `${q}%`;
    $("[data-quality-text]").textContent = `${q}% · ${q >= 85 ? "Excellent" : q >= 70 ? "Good" : q >= 50 ? "Fair" : "Poor"}`;
    const found = FIELDS.filter((k) => data.fields[k]?.value).length;
    $("[data-scan-summary]").textContent = `${found} field${found === 1 ? "" : "s"} found in ${(data.elapsed_ms / 1000).toFixed(1)} s`
      + (data.card_detected ? " · card edges detected and straightened" : "");
    const warn = $("[data-warning]");
    warn.hidden = !data.warning; warn.textContent = data.warning || "";
    $("[data-raw]").textContent = data.raw_text || "(no text recognised)";
    updatePreview();
    form.elements.full_name.focus({ preventScroll: true });
  }

  function updatePreview() {
    const v = (k) => form.elements[k].value.trim();
    const name = v("full_name");
    $('[data-preview="full_name"]').textContent = name || "Name";
    $('[data-preview="job_title"]').textContent = v("job_title");
    $('[data-preview="company"]').textContent = v("company");
    const initials = (name || v("company") || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
    $('[data-preview="initials"]').textContent = initials || "?";
  }

  function payload() {
    const data = Object.fromEntries(new FormData(form));
    data.ocr_confidence = lastScan?.ocr_confidence ?? null;
    return data;
  }

  function showErrors(errors = {}) {
    $$("[data-error-for]", form).forEach((el) => { el.textContent = ""; });
    Object.entries(errors).forEach(([k, msg]) => { const el = $(`[data-error-for="${k}"]`, form); if (el) el.textContent = msg; });
  }

  // ---------------------------------------------------------------- events
  $$("[data-file]").forEach((input) => input.addEventListener("change", () => {
    const file = input.files?.[0];
    if (file) scan(file, file.name);
  }));
  ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("is-drag"); }));
  ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("is-drag"); }));
  dz.addEventListener("drop", (e) => { const file = e.dataTransfer?.files?.[0]; if (file) scan(file, file.name); });
  dz.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === " ") && preview.hidden) { e.preventDefault(); $("[data-file]").click(); }
  });
  document.addEventListener("paste", (e) => {
    const item = [...(e.clipboardData?.items || [])].find((i) => i.type.startsWith("image/"));
    if (item) scan(item.getAsFile(), "pasted.png");
  });
  $$("[data-sample]").forEach((b) => b.addEventListener("click", async () => {
    const res = await fetch(b.dataset.sample);
    const blob = await res.blob();
    scan(blob, b.dataset.sample.split("/").pop());
  }));
  resetBtn.addEventListener("click", reset);
  form.addEventListener("input", updatePreview);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    showErrors();
    const btn = $("[data-save]");
    btn.disabled = true;
    try {
      await api("/api/contacts", { json: payload() });
      setStep(4);
      toast("Contact saved to My contacts.");
      btn.innerHTML = btn.innerHTML.replace("Save contact", "Saved");
      setTimeout(() => { btn.innerHTML = btn.innerHTML.replace("Saved", "Save contact"); btn.disabled = false; }, 2500);
      return;
    } catch (err) {
      if (err.data?.errors) showErrors(err.data.errors); else toast(err.message);
    }
    btn.disabled = false;
  });

  $("[data-vcard]").addEventListener("click", async () => {
    showErrors();
    try {
      const blob = await api("/api/vcard", { json: payload() });
      const name = (form.elements.full_name.value.trim() || "contact").replace(/[^\w ]+/g, "").replace(/\s+/g, "_");
      download(blob, `${name || "contact"}.vcf`);
      setStep(4);
    } catch (err) {
      if (err.data?.errors) showErrors(err.data.errors); else toast(err.message);
    }
  });
})();
