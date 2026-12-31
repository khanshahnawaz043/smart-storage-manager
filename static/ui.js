// Adds fast loading spinner + double-click prevention to action buttons in the Flask/desktop app.
document.addEventListener("DOMContentLoaded", () => {
  function markButtonLoading(btn, label) {
    if (!btn || btn.dataset.loading === "1") return;
    btn.dataset.loading = "1";
    btn.dataset.originalHtml = btn.innerHTML;
    btn.disabled = true;
    btn.setAttribute("aria-busy", "true");
    btn.innerHTML = `<span class="ssm-spinner" aria-hidden="true"></span>${label}`;
  }

  // Form submit buttons (Upload, Refresh, Remove, Continue, Logout)
  document.querySelectorAll("form").forEach((form) => {
    form.addEventListener("submit", () => {
      const btn = form.querySelector('button[type="submit"]');
      if (!btn || btn.classList.contains("logout-btn")) return;
      const customLabel = btn.dataset.loadingText || (
        form.action.includes("/upload") ? "Uploading..." :
        form.action.includes("/refresh") ? "Refreshing..." :
        form.action.includes("/delete") ? "Removing..." :
        form.action.includes("/add-account") ? "Opening Google..." :
        "Loading..."
      );
      markButtonLoading(btn, customLabel);
    });
  });

  // Scan links that wrap a button
  document.querySelectorAll('a[href^="/scan/"] button').forEach((btn) => {
    btn.addEventListener("click", () => {
      markButtonLoading(btn, "Scanning...");
    });
  });

  // Restore buttons when navigating back via bfcache
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) {
      document.querySelectorAll('button[data-loading="1"]').forEach((btn) => {
        btn.disabled = false;
        btn.removeAttribute("aria-busy");
        if (btn.dataset.originalHtml) btn.innerHTML = btn.dataset.originalHtml;
        delete btn.dataset.loading;
      });
    }
  });
});
