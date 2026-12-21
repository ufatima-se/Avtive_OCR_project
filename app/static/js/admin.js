/* Admin console: size bar charts from data attributes (CSP-safe, no inline styles). */
document.querySelectorAll("[data-width]").forEach((el) => {
  el.style.width = `${Math.max(2, Math.min(100, Number(el.dataset.width) || 0))}%`;
});
