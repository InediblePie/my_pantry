// Run before the stylesheet paints. Theme preferences belong to this browser, not the account.
(() => {
  const storageKey = 'my-pantry-theme';
  const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
  let preference;
  try { preference = localStorage.getItem(storageKey); } catch { /* Storage may be disabled. */ }
  if (!['light', 'dark'].includes(preference)) preference = null;
  // Set CSS theme variables and keep visible controls' accessible pressed state in sync.
  const apply = theme => {
    document.documentElement.dataset.theme = theme;
    document.querySelectorAll('[data-theme-toggle]').forEach(button => {
      button.setAttribute('aria-pressed', String(theme === 'dark'));
      button.querySelector('[data-theme-icon]').textContent = theme === 'dark' ? '☀' : '☾';
    });
  };
  apply(preference || (systemTheme.matches ? 'dark' : 'light'));
  // Header buttons do not exist during the early theme selection, so wire them after parsing.
  document.addEventListener('DOMContentLoaded', () => {
    apply(document.documentElement.dataset.theme);
    document.querySelectorAll('[data-theme-toggle]').forEach(button => {
      // An explicit toggle overrides system appearance and persists when storage is available.
      button.addEventListener('click', () => {
        preference = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
        try { localStorage.setItem(storageKey, preference); } catch { /* Keep working for this page. */ }
        apply(preference);
      });
    });
  });
  // Follow live OS changes only until the household member makes an explicit choice.
  systemTheme.addEventListener('change', event => {
    if (!preference) apply(event.matches ? 'dark' : 'light');
  });
  // Storage events carry preference changes from other tabs; clearing the key restores OS mode.
  window.addEventListener('storage', event => {
    if (event.key === storageKey) {
      preference = ['light', 'dark'].includes(event.newValue) ? event.newValue : null;
      apply(preference || (systemTheme.matches ? 'dark' : 'light'));
    }
  });
})();

