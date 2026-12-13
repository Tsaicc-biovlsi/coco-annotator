/** Light or dark theme: <html data-theme> (theme.css) and Bootstrap's
 * data-bs-theme; remembered in this browser. index.html applies it before
 * the page draws. */
const KEY = "ca-theme";

export function currentTheme() {
  return document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
}

export function setTheme(theme) {
  const value = theme === "light" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", value);
  document.documentElement.setAttribute("data-bs-theme", value);
  try {
    localStorage.setItem(KEY, value);
  } catch {
    // private window: only this visit
  }
  return value;
}
