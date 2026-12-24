/* global document, localStorage, matchMedia, addEventListener */
// Runs before the first paint, so the page never flashes in the other theme. The CSP allows no inline script.
(() => {
  const system = matchMedia("(prefers-color-scheme: dark)");
  const apply = () => {
    let saved = null;
    try {
      saved = localStorage.getItem("theme");
    } catch {
      // The browser blocks the storage. The device decides.
    }
    const dark = saved === "dark" || (saved !== "light" && system.matches);
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    document.querySelector('meta[name="theme-color"]').content = dark ? "#101828" : "#1d3fa6";
  };
  apply();
  system.addEventListener("change", apply);
  addEventListener("storage", apply); // Another tab changed it.
  addEventListener("themechange", apply); // The switch on this page did.
})();
