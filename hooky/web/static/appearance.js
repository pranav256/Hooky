(() => {
  const key = "hooky-appearance";
  const media = window.matchMedia("(prefers-color-scheme: dark)");
  let preference = "system";
  try { preference = localStorage.getItem(key) || "system"; } catch { /* Keep system appearance when browser storage is unavailable. */ }
  const apply = (value) => {
    preference = ["system", "light", "dark"].includes(value) ? value : "system";
    document.documentElement.dataset.appearance = preference;
    document.documentElement.dataset.theme = preference === "system" ? (media.matches ? "dark" : "light") : preference;
    document.querySelectorAll("[data-appearance]").forEach((control) => { control.value = preference; });
  };
  apply(preference);
  media.addEventListener("change", () => apply(preference));
  window.addEventListener("storage", (event) => { if (event.key === key) apply(event.newValue); });
  document.addEventListener("change", (event) => {
    if (!event.target.matches("[data-appearance]")) return;
    apply(event.target.value);
    try { localStorage.setItem(key, preference); } catch { /* The selected appearance still applies for this page. */ }
  });
  document.addEventListener("DOMContentLoaded", () => apply(preference), { once: true });
})();
