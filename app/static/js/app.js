(() => {
  const THEME_KEY = "inkwell-theme";

  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") || "" : "";
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem(THEME_KEY, theme);
    const btn = document.getElementById("theme-toggle");
    if (btn) {
      const isDark = theme === "dark";
      btn.setAttribute("aria-pressed", String(isDark));
      btn.setAttribute("title", isDark ? "Switch to light mode" : "Switch to dark mode");
      const icon = btn.querySelector("[data-theme-icon]");
      if (icon) {
        icon.textContent = isDark ? "☀" : "☾";
      }
    }
  }

  function initThemeToggle() {
    const current = document.documentElement.getAttribute("data-theme") || "light";
    applyTheme(current);
    const btn = document.getElementById("theme-toggle");
    if (!btn) return;
    btn.addEventListener("click", () => {
      const active = document.documentElement.getAttribute("data-theme") || "light";
      applyTheme(active === "dark" ? "light" : "dark");
    });
  }

  function initMobileDrawer() {
    const openBtn = document.getElementById("mobile-menu-open");
    const closeBtn = document.getElementById("mobile-menu-close");
    const drawer = document.getElementById("mobile-drawer");
    const backdrop = document.getElementById("mobile-drawer-backdrop");
    if (!openBtn || !drawer || !backdrop) return;

    function setOpen(open) {
      drawer.classList.toggle("is-open", open);
      backdrop.classList.toggle("is-open", open);
      openBtn.setAttribute("aria-expanded", String(open));
      drawer.setAttribute("aria-hidden", String(!open));
    }

    openBtn.addEventListener("click", () => setOpen(true));
    if (closeBtn) closeBtn.addEventListener("click", () => setOpen(false));
    backdrop.addEventListener("click", () => setOpen(false));
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && drawer.classList.contains("is-open")) {
        setOpen(false);
      }
    });
  }

  function initReadingProgress() {
    const bar = document.getElementById("reading-progress-bar");
    const article = document.getElementById("article-body");
    if (!bar || !article) return;

    let ticking = false;
    function update() {
      const rect = article.getBoundingClientRect();
      const total = Math.max(1, article.offsetHeight - window.innerHeight * 0.6);
      const scrolled = Math.min(total, Math.max(0, -rect.top + window.innerHeight * 0.2));
      const pct = Math.min(100, Math.max(0, (scrolled / total) * 100));
      bar.style.width = `${pct.toFixed(1)}%`;
      ticking = false;
    }

    window.addEventListener(
      "scroll",
      () => {
        if (!ticking) {
          window.requestAnimationFrame(update);
          ticking = true;
        }
      },
      { passive: true }
    );
    update();
  }

  function toast(message, variant = "info", durationMs = 3600) {
    const container = document.getElementById("toast-container");
    if (!container) return;

    const item = document.createElement("div");
    item.className = `toast toast--${variant}`;
    item.setAttribute("role", "status");

    const text = document.createElement("span");
    text.textContent = message;

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "toast__close";
    closeBtn.setAttribute("aria-label", "Dismiss notification");
    closeBtn.textContent = "×";
    closeBtn.addEventListener("click", () => item.remove());

    item.append(text, closeBtn);
    container.appendChild(item);

    if (durationMs > 0) {
      window.setTimeout(() => {
        if (item.isConnected) item.remove();
      }, durationMs);
    }
  }

  async function apiFetch(url, options = {}) {
    const headers = new Headers(options.headers || {});
    if (!headers.has("X-CSRFToken")) {
      headers.set("X-CSRFToken", getCsrfToken());
    }
    if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    return fetch(url, { ...options, headers, credentials: "same-origin" });
  }

  window.Inkwell = {
    toast,
    apiFetch,
    getCsrfToken,
  };

  document.addEventListener("DOMContentLoaded", () => {
    initThemeToggle();
    initMobileDrawer();
    initReadingProgress();
  });
})();
