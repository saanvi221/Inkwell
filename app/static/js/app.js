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

    return { close: () => setOpen(false) };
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
    const response = await fetch(url, { ...options, headers, credentials: "same-origin" });
    if (window.InkwellTelemetry && typeof window.InkwellTelemetry.recordResponse === "function") {
      window.InkwellTelemetry.recordResponse(url, response);
    }
    return response;
  }

  function initPasswordControls() {
    document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetId = btn.getAttribute("data-toggle-password");
        const input = document.getElementById(targetId);
        if (!input) return;
        const showing = input.type === "text";
        input.type = showing ? "password" : "text";
        btn.textContent = showing ? "Show" : "Hide";
        btn.setAttribute("aria-pressed", String(!showing));
      });
    });

    const pwdInput = document.getElementById("register-password");
    const bar = document.getElementById("password-strength-bar");
    const label = document.getElementById("password-strength-label");
    if (!pwdInput || !bar || !label) return;

    pwdInput.addEventListener("input", () => {
      const val = pwdInput.value || "";
      let score = 0;
      if (val.length >= 8) score += 1;
      if (val.length >= 12) score += 1;
      if (/[A-Z]/.test(val) && /[a-z]/.test(val)) score += 1;
      if (/\d/.test(val) || /[^A-Za-z0-9]/.test(val)) score += 1;

      const labels = ["Minimum 8 characters.", "Weak", "Fair", "Strong", "Very strong"];
      const widths = ["0%", "25%", "50%", "75%", "100%"];
      bar.style.width = widths[val.length === 0 ? 0 : Math.max(1, score)];
      bar.dataset.level = String(val.length === 0 ? 0 : Math.max(1, score));
      label.textContent = val.length === 0 ? labels[0] : `Strength: ${labels[Math.max(1, score)]}`;
    });
  }

  function buildPostCard(item) {
    const article = document.createElement("article");
    article.className = "post-card";

    const mediaLink = document.createElement("a");
    mediaLink.href = `/posts/${encodeURIComponent(item.slug)}`;
    mediaLink.className = "post-card__media";

    if (item.cover_image_url) {
      const img = document.createElement("img");
      img.src = item.cover_image_url;
      img.alt = item.title;
      img.className = "cover-img";
      img.loading = "lazy";
      mediaLink.appendChild(img);
    } else {
      const fallback = document.createElement("div");
      fallback.className = "cover-fallback";
      const mono = document.createElement("span");
      mono.className = "cover-fallback__mono";
      mono.textContent = item.tags && item.tags.length > 0 ? item.tags[0].name : "Essay";
      const glyph = document.createElement("span");
      glyph.className = "cover-fallback__glyph";
      glyph.textContent = (item.title || "I").slice(0, 1).toUpperCase();
      fallback.append(mono, glyph);
      mediaLink.appendChild(fallback);
    }

    const heading = document.createElement("h2");
    heading.className = "post-card__title";
    const titleLink = document.createElement("a");
    titleLink.href = `/posts/${encodeURIComponent(item.slug)}`;
    titleLink.textContent = item.title;
    heading.appendChild(titleLink);

    article.append(mediaLink, heading);

    if (item.excerpt) {
      const excerpt = document.createElement("p");
      excerpt.className = "post-card__excerpt";
      excerpt.textContent = item.excerpt;
      article.appendChild(excerpt);
    }

    const meta = document.createElement("div");
    meta.className = "post-meta";
    const author = document.createElement("span");
    author.className = "post-meta__author";
    author.textContent = item.author ? item.author.display_name : "Inkwell Author";
    meta.appendChild(author);

    if (item.published_label) {
      const dot1 = document.createElement("span");
      dot1.className = "post-meta__dot";
      dot1.textContent = "·";
      const time = document.createElement("time");
      time.dateTime = item.published_at || "";
      time.textContent = item.published_label;
      meta.append(dot1, time);
    }

    const dot2 = document.createElement("span");
    dot2.className = "post-meta__dot";
    dot2.textContent = "·";
    const readTime = document.createElement("span");
    readTime.textContent = `${item.reading_time_minutes || 1} min read`;
    meta.append(dot2, readTime);

    article.appendChild(meta);
    return article;
  }

  function initLoadMore() {
    const btn = document.getElementById("load-more-btn");
    const grid = document.getElementById("posts-grid");
    const skeletons = document.getElementById("feed-skeletons");
    const skeletonTpl = document.getElementById("skeleton-card-template");
    if (!btn || !grid) return;

    btn.addEventListener("click", async () => {
      const cursor = btn.getAttribute("data-cursor");
      const tag = btn.getAttribute("data-tag") || "";
      if (!cursor) return;

      btn.disabled = true;
      btn.textContent = "Loading...";

      if (skeletons && skeletonTpl) {
        skeletons.innerHTML = "";
        for (let i = 0; i < 2; i += 1) {
          skeletons.appendChild(skeletonTpl.content.cloneNode(true));
        }
        skeletons.hidden = false;
      }

      try {
        const params = new URLSearchParams({ cursor, limit: "12" });
        if (tag) params.set("tag", tag);
        const res = await apiFetch(`/api/posts?${params.toString()}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();

        (data.items || []).forEach((item) => {
          grid.appendChild(buildPostCard(item));
        });

        if (data.has_more && data.next_cursor) {
          btn.setAttribute("data-cursor", data.next_cursor);
          btn.disabled = false;
          btn.textContent = "Load more articles";
        } else {
          const wrap = document.getElementById("load-more-wrap");
          if (wrap) wrap.remove();
        }
      } catch (err) {
        toast("Could not load more articles.", "error");
        btn.disabled = false;
        btn.textContent = "Load more articles";
      } finally {
        if (skeletons) {
          skeletons.hidden = true;
          skeletons.innerHTML = "";
        }
      }
    });
  }

  function appendSafeMarkedText(container, rawText) {
    const text = String(rawText || "");
    const parts = text.split(/(<mark>.*?<\/mark>)/gi);
    parts.forEach((part) => {
      const match = /^<mark>(.*)<\/mark>$/i.exec(part);
      if (match) {
        const mark = document.createElement("mark");
        mark.textContent = match[1];
        container.appendChild(mark);
      } else if (part) {
        container.appendChild(document.createTextNode(part));
      }
    });
  }

  function initCommandPalette(drawerApi) {
    const backdrop = document.getElementById("search-modal-backdrop");
    const input = document.getElementById("search-modal-input");
    const resultsEl = document.getElementById("search-results");
    const closeBtn = document.getElementById("search-modal-close");
    const triggerBtn = document.getElementById("search-trigger");
    const mobileTriggerBtn = document.getElementById("mobile-search-trigger");
    const telemetryWrap = document.getElementById("search-telemetry");
    const modeBadge = document.getElementById("search-mode-badge");
    const timeBadge = document.getElementById("search-time-badge");

    if (!backdrop || !input || !resultsEl) return;

    let debounceTimer = null;
    let activeIndex = -1;
    let currentItems = [];

    function renderEmpty(title, hint) {
      resultsEl.innerHTML = "";
      const box = document.createElement("div");
      box.className = "cmd-empty";
      const t = document.createElement("p");
      t.className = "cmd-empty__title";
      t.textContent = title;
      const h = document.createElement("p");
      h.className = "cmd-empty__hint";
      h.textContent = hint;
      box.append(t, h);
      resultsEl.appendChild(box);
    }

    function updateSelection(newIndex) {
      const nodes = resultsEl.querySelectorAll(".cmd-item");
      if (nodes.length === 0) {
        activeIndex = -1;
        return;
      }
      activeIndex = ((newIndex % nodes.length) + nodes.length) % nodes.length;
      nodes.forEach((node, idx) => {
        node.classList.toggle("is-selected", idx === activeIndex);
        node.setAttribute("aria-selected", String(idx === activeIndex));
      });
      nodes[activeIndex].scrollIntoView({ block: "nearest" });
    }

    function renderResults(data, query) {
      currentItems = data.items || [];
      activeIndex = currentItems.length > 0 ? 0 : -1;

      if (telemetryWrap && modeBadge && timeBadge) {
        telemetryWrap.hidden = false;
        modeBadge.textContent = data.query_mode || "GIN-FTS";
        timeBadge.textContent = `${data.elapsed_ms ?? 0} ms`;
      }

      if (currentItems.length === 0) {
        renderEmpty(`No results for "${query}"`, "Try a different keyword or browse by topic tag.");
        return;
      }

      resultsEl.innerHTML = "";
      currentItems.forEach((item, idx) => {
        const link = document.createElement("a");
        link.href = `/posts/${encodeURIComponent(item.slug)}`;
        link.className = `cmd-item${idx === 0 ? " is-selected" : ""}`;
        link.setAttribute("role", "option");
        link.setAttribute("aria-selected", String(idx === 0));

        const titleRow = document.createElement("div");
        titleRow.className = "cmd-item__title";
        titleRow.textContent = item.title;

        const metaRow = document.createElement("div");
        metaRow.className = "cmd-item__meta";
        const authorName = item.author ? item.author.display_name : "Author";
        metaRow.textContent = `${authorName}${item.published_label ? ` · ${item.published_label}` : ""}`;

        const snippetRow = document.createElement("p");
        snippetRow.className = "cmd-item__snippet";
        appendSafeMarkedText(snippetRow, item.snippet || item.excerpt || "");

        link.append(titleRow, metaRow, snippetRow);
        resultsEl.appendChild(link);
      });
    }

    function openModal() {
      if (drawerApi && typeof drawerApi.close === "function") drawerApi.close();
      backdrop.classList.add("is-open");
      backdrop.setAttribute("aria-hidden", "false");
      window.setTimeout(() => input.focus(), 20);
    }

    function closeModal() {
      backdrop.classList.remove("is-open");
      backdrop.setAttribute("aria-hidden", "true");
    }

    async function runSearch(query) {
      const trimmed = query.trim();
      if (!trimmed) {
        if (telemetryWrap) telemetryWrap.hidden = true;
        currentItems = [];
        activeIndex = -1;
        renderEmpty(
          "Command Palette Search",
          "Type keywords to search published essays using PostgreSQL GIN full-text search."
        );
        return;
      }

      try {
        const params = new URLSearchParams({ q: trimmed, limit: "8" });
        const res = await apiFetch(`/api/posts?${params.toString()}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (input.value.trim() === trimmed) {
          renderResults(data, trimmed);
        }
      } catch (err) {
        renderEmpty("Search unavailable", "Could not complete search request.");
      }
    }

    if (triggerBtn) triggerBtn.addEventListener("click", openModal);
    if (mobileTriggerBtn) mobileTriggerBtn.addEventListener("click", openModal);
    if (closeBtn) closeBtn.addEventListener("click", closeModal);
    backdrop.addEventListener("click", (event) => {
      if (event.target === backdrop) closeModal();
    });

    input.addEventListener("input", () => {
      window.clearTimeout(debounceTimer);
      debounceTimer = window.setTimeout(() => runSearch(input.value), 250);
    });

    input.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        updateSelection(activeIndex + 1);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        updateSelection(activeIndex - 1);
      } else if (event.key === "Enter" && activeIndex >= 0 && currentItems[activeIndex]) {
        event.preventDefault();
        window.location.href = `/posts/${encodeURIComponent(currentItems[activeIndex].slug)}`;
      }
    });

    document.addEventListener("keydown", (event) => {
      const tag = document.activeElement ? document.activeElement.tagName : "";
      const isEditable =
        tag === "INPUT" ||
        tag === "TEXTAREA" ||
        tag === "SELECT" ||
        (document.activeElement && document.activeElement.isContentEditable);

      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        if (backdrop.classList.contains("is-open")) closeModal();
        else openModal();
        return;
      }

      if (event.key === "/" && !isEditable && !backdrop.classList.contains("is-open")) {
        event.preventDefault();
        openModal();
        return;
      }

      if (event.key === "Escape" && backdrop.classList.contains("is-open")) {
        closeModal();
      }
    });
  }

  function initAdminDeleteModal() {
    const backdrop = document.getElementById("admin-delete-modal-backdrop");
    const cancelBtn = document.getElementById("admin-delete-cancel");
    const confirmBtn = document.getElementById("admin-delete-confirm");
    if (!backdrop || !cancelBtn || !confirmBtn) return;

    let pendingForm = null;
    document.querySelectorAll(".js-admin-delete-form").forEach((form) => {
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        pendingForm = form;
        backdrop.classList.add("is-open");
        backdrop.setAttribute("aria-hidden", "false");
      });
    });

    function close() {
      pendingForm = null;
      backdrop.classList.remove("is-open");
      backdrop.setAttribute("aria-hidden", "true");
    }

    cancelBtn.addEventListener("click", close);
    backdrop.addEventListener("click", (event) => {
      if (event.target === backdrop) close();
    });
    confirmBtn.addEventListener("click", () => {
      if (pendingForm) pendingForm.submit();
    });
  }

  function initBenchmarkProbe() {
    const btn = document.getElementById("bench-probe-btn");
    const statusEl = document.getElementById("bench-health-status");
    if (!btn || !statusEl) return;

    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        const res = await apiFetch("/health");
        const data = await res.json();
        const ms = res.headers.get("X-Response-Time-Ms") || "0";
        statusEl.textContent = `DB: ${data.db} · Cache: ${data.cache_backend} (${data.cache}) · ${ms}ms`;
      } catch (e) {
        statusEl.textContent = "Health probe failed";
      } finally {
        btn.disabled = false;
      }
    });
  }

  window.Inkwell = {
    toast,
    apiFetch,
    getCsrfToken,
  };

  document.addEventListener("DOMContentLoaded", () => {
    initThemeToggle();
    const drawerApi = initMobileDrawer();
    initReadingProgress();
    initPasswordControls();
    initLoadMore();
    initCommandPalette(drawerApi);
    initAdminDeleteModal();
    initBenchmarkProbe();
  });
})();
