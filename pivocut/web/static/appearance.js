(() => {
  const key = "pivocut-appearance";
  const legacyKey = "hooky-appearance";
  const media = window.matchMedia("(prefers-color-scheme: dark)");
  let preference = "dark";
  try {
    const saved = localStorage.getItem(key);
    preference = ["system", "light", "dark"].includes(saved) ? saved : localStorage.getItem(legacyKey) || "dark";
    if (["system", "light", "dark"].includes(preference)) localStorage.setItem(key, preference);
  } catch { /* Keep the default when storage is unavailable. */ }
  const apply = (value) => {
    preference = ["system", "light", "dark"].includes(value) ? value : "dark";
    document.documentElement.dataset.appearance = preference;
    document.documentElement.dataset.theme = preference === "system" ? (media.matches ? "dark" : "light") : preference;
    document.querySelectorAll("[data-appearance]").forEach((control) => { control.value = preference; });
    document.querySelectorAll("[data-appearance-toggle]").forEach((control) => {
      control.setAttribute("aria-pressed", String(document.documentElement.dataset.theme === "dark"));
    });
  };
  apply(preference);
  media.addEventListener("change", () => apply(preference));
  window.addEventListener("storage", (event) => { if (event.key === key) apply(event.newValue); });
  document.addEventListener("change", (event) => {
    if (!event.target.matches("[data-appearance]")) return;
    apply(event.target.value);
    try { localStorage.setItem(key, preference); } catch { /* The selected appearance still applies for this page. */ }
  });
  document.addEventListener("click", (event) => {
    if (!event.target.closest?.("[data-appearance-toggle]")) return;
    apply(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
    try { localStorage.setItem(key, preference); } catch { /* The selected appearance still applies for this page. */ }
  });
  document.addEventListener("DOMContentLoaded", () => apply(preference), { once: true });
})();
