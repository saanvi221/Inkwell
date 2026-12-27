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
      btn.setAttribute("title", isDark ? "Switch to Warm Paper" : "Switch to Midnight Desk");
      const icon = btn.querySelector("[data-theme-icon]");
      if (icon) icon.textContent = isDark ? "☀" : "☾";
    }
  }

  function toggleTheme() {
    const active = document.documentElement.getAttribute("data-theme") || "light";
    applyTheme(active === "dark" ? "light" : "dark");
  }

  function initThemeToggle() {
    const current = document.documentElement.getAttribute("data-theme") || "light";
    applyTheme(current);
    const btn = document.getElementById("theme-toggle");
    if (btn) btn.addEventListener("click", toggleTheme);
    document.querySelectorAll(".js-cmd-toggle-theme").forEach((el) => {
      el.addEventListener("click", toggleTheme);
    });
  }

  function initMobileDrawer() {
    const openBtn = document.getElementById("mobile-menu-open");
    const closeBtn = document.getElementById("mobile-menu-close");
    const drawer = document.getElementById("mobile-drawer");
    const backdrop = document.getElementById("mobile-drawer-backdrop");
    if (!openBtn || !drawer || !backdrop) return null;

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
      if (event.key === "Escape" && drawer.classList.contains("is-open")) setOpen(false);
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
      bar.style.width = `${Math.min(100, Math.max(0, (scrolled / total) * 100)).toFixed(1)}%`;
      ticking = false;
    }

    window.addEventListener("scroll", () => {
      if (!ticking) {
        window.requestAnimationFrame(update);
        ticking = true;
      }
    }, { passive: true });
    update();
  }

  function initReaderControls() {
    const article = document.getElementById("article-body");
    if (!article) return;

    const decBtn = document.getElementById("reader-font-dec");
    const incBtn = document.getElementById("reader-font-inc");
    const fontBtn = document.getElementById("reader-font-toggle");
    const sepiaBtn = document.getElementById("reader-sepia-toggle");
    const focusBtn = document.getElementById("reader-focus-toggle");

    let sizeRem = 1.1875;
    function setSize(next) {
      sizeRem = Math.min(1.5, Math.max(0.95, next));
      document.documentElement.style.setProperty("--prose-size", `${sizeRem.toFixed(3)}rem`);
    }

    if (decBtn) decBtn.addEventListener("click", () => setSize(sizeRem - 0.1));
    if (incBtn) incBtn.addEventListener("click", () => setSize(sizeRem + 0.1));

    if (fontBtn) {
      fontBtn.addEventListener("click", () => {
        const isSans = document.body.classList.toggle("reader-sans");
        fontBtn.textContent = isSans ? "Serif" : "Sans";
        fontBtn.setAttribute("aria-pressed", String(isSans));
        fontBtn.classList.toggle("is-active", isSans);
      });
    }

    if (sepiaBtn) {
      sepiaBtn.addEventListener("click", () => {
        const isSepia = document.body.classList.toggle("reading-sepia");
        sepiaBtn.setAttribute("aria-pressed", String(isSepia));
        sepiaBtn.classList.toggle("is-active", isSepia);
      });
    }

    if (focusBtn) {
      focusBtn.addEventListener("click", () => {
        const isFocus = document.body.classList.toggle("focus-mode");
        focusBtn.setAttribute("aria-pressed", String(isFocus));
        focusBtn.classList.toggle("is-active", isFocus);
        focusBtn.textContent = isFocus ? "Exit Focus" : "Focus";
      });
    }
  }

  function initArticleToc() {
    const article = document.getElementById("article-body");
    const toc = document.getElementById("article-toc");
    const list = document.getElementById("article-toc-list");
    const layout = document.getElementById("reading-layout");
    if (!article || !toc || !list) return;

    const headings = Array.from(article.querySelectorAll("h2, h3"));
    if (headings.length < 2) {
      if (layout) layout.classList.add("no-toc");
      return;
    }

    const linksById = new Map();
    headings.forEach((h, idx) => {
      if (!h.id) h.id = `section-${idx + 1}`;
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = `#${h.id}`;
      a.className = `article-toc__link ${h.tagName.toLowerCase() === "h3" ? "level-3" : ""}`;
      a.textContent = h.textContent || "";
      li.appendChild(a);
      list.appendChild(li);
      linksById.set(h.id, a);
    });
    toc.hidden = false;

    if ("IntersectionObserver" in window) {
      const observer = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              linksById.forEach((el) => el.classList.remove("is-active"));
              const active = linksById.get(entry.target.id);
              if (active) active.classList.add("is-active");
            }
          });
        },
        { rootMargin: "-20% 0px -70% 0px" }
      );
      headings.forEach((h) => observer.observe(h));
    }
  }

  function initCopyCodeButtons() {
    const article = document.getElementById("article-body");
    if (!article) return;

    article.querySelectorAll("pre").forEach((pre) => {
      if (pre.parentElement && pre.parentElement.classList.contains("code-block-wrap")) return;
      const wrap = document.createElement("div");
      wrap.className = "code-block-wrap";
      pre.parentNode.insertBefore(wrap, pre);
      wrap.appendChild(pre);

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "copy-code-btn";
      btn.textContent = "Copy";
      btn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(pre.innerText || pre.textContent || "");
          btn.textContent = "Copied";
          window.setTimeout(() => (btn.textContent = "Copy"), 1500);
        } catch (e) {
          toast("Could not copy code.", "error");
        }
      });
      wrap.appendChild(btn);
    });
  }

  function initLightbox() {
    const backdrop = document.getElementById("lightbox-backdrop");
    const modalImg = document.getElementById("lightbox-img");
    if (!backdrop || !modalImg) return;

    function close() {
      backdrop.classList.remove("is-open");
      backdrop.setAttribute("aria-hidden", "true");
    }

    document.querySelectorAll(".js-lightbox-img, #article-body img").forEach((img) => {
      img.addEventListener("click", () => {
        modalImg.src = img.src;
        modalImg.alt = img.alt || "";
        backdrop.classList.add("is-open");
        backdrop.setAttribute("aria-hidden", "false");
      });
    });

    backdrop.addEventListener("click", close);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && backdrop.classList.contains("is-open")) close();
    });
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

  function initBookmarks() {
    document.addEventListener("click", async (event) => {
      const btn = event.target.closest(".js-bookmark-btn");
      if (!btn) return;
      const postId = btn.getAttribute("data-post-id");
      if (!postId) return;

      const mainEl = document.getElementById("main-content");
      if (mainEl && mainEl.dataset.authenticated !== "true") {
        window.location.href = `/login?next=${encodeURIComponent(window.location.pathname)}`;
        return;
      }

      btn.disabled = true;
      try {
        const res = await apiFetch(`/api/bookmarks/${postId}`, { method: "POST" });
        if (res.status === 401) {
          window.location.href = `/login?next=${encodeURIComponent(window.location.pathname)}`;
          return;
        }
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Could not update bookmark");

        const saved = Boolean(data.bookmarked);
        btn.setAttribute("aria-pressed", String(saved));
        btn.classList.toggle("is-saved", saved);
        btn.classList.toggle("is-active", saved);
        if (btn.textContent.includes("Save")) {
          btn.textContent = saved ? "★ Saved" : "☆ Save";
        } else {
          btn.textContent = saved ? "★" : "☆";
        }

        if (!saved && btn.getAttribute("data-remove-card") === "true") {
          const card = btn.closest("[data-bookmark-card]");
          if (card) card.remove();
        }
        toast(saved ? "Saved to Reading List." : "Removed from Reading List.", "info", 2200);
      } catch (err) {
        toast(err.message || "Bookmark failed.", "error");
      } finally {
        btn.disabled = false;
      }
    });
  }

  function initPasswordControls() {
    document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const input = document.getElementById(btn.getAttribute("data-toggle-password"));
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
      if (val.length >= 10) score += 1;
      if (val.length >= 14) score += 1;
      if (/[A-Z]/.test(val) && /[a-z]/.test(val)) score += 1;
      if (/\d/.test(val) || /[^A-Za-z0-9]/.test(val)) score += 1;

      const labels = ["Minimum 10 characters.", "Weak", "Fair", "Strong", "Very strong"];
      const widths = ["0%", "25%", "50%", "75%", "100%"];
      bar.style.width = widths[val.length === 0 ? 0 : Math.max(1, score)];
      bar.dataset.level = String(val.length === 0 ? 0 : Math.max(1, score));
      label.textContent = val.length === 0 ? labels[0] : `Strength: ${labels[Math.max(1, score)]}`;
    });
  }

  function initAuthTabsAndOtp() {
    const tabs = document.querySelectorAll("[data-auth-tab]");
    const panels = document.querySelectorAll("[data-auth-panel]");
    if (tabs.length === 0) return;

    tabs.forEach((tab) => {
      tab.addEventListener("click", () => {
        const target = tab.getAttribute("data-auth-tab");
        tabs.forEach((t) => {
          const active = t === tab;
          t.classList.toggle("is-active", active);
          t.setAttribute("aria-selected", String(active));
        });
        panels.forEach((p) => {
          p.hidden = p.getAttribute("data-auth-panel") !== target;
        });
      });
    });

    document.querySelectorAll(".js-otp-flow").forEach((flow) => {
      const channel = flow.getAttribute("data-otp-channel");
      const nextUrl = flow.getAttribute("data-next") || "";
      const idInput = flow.querySelector("[data-otp-identifier]");
      const sendBtn = flow.querySelector("[data-otp-send]");
      const codeGroup = flow.querySelector("[data-otp-code-group]");
      const codeInput = flow.querySelector("[data-otp-code]");
      const verifyBtn = flow.querySelector("[data-otp-verify]");
      const errBox = flow.querySelector("[data-otp-error]");
      const noticeBox = flow.querySelector("[data-otp-notice]");
      let countdownTimer = null;

      function showErr(msg) {
        if (noticeBox) noticeBox.hidden = true;
        if (errBox) {
          errBox.textContent = msg;
          errBox.hidden = false;
        }
      }

      function showNotice(msg) {
        if (errBox) errBox.hidden = true;
        if (noticeBox) {
          noticeBox.textContent = msg;
          noticeBox.hidden = false;
        }
      }

      function startCooldown(seconds) {
        let remaining = seconds;
        sendBtn.disabled = true;
        window.clearInterval(countdownTimer);
        countdownTimer = window.setInterval(() => {
          remaining -= 1;
          if (remaining <= 0) {
            window.clearInterval(countdownTimer);
            sendBtn.disabled = false;
            sendBtn.textContent = "Resend code";
          } else {
            sendBtn.textContent = `Resend in ${remaining}s`;
          }
        }, 1000);
        sendBtn.textContent = `Resend in ${remaining}s`;
      }

      if (sendBtn && idInput) {
        sendBtn.addEventListener("click", async () => {
          const identifier = idInput.value.trim();
          if (!identifier) {
            showErr(channel === "email" ? "Enter your email address." : "Enter your phone number in E.164 format.");
            return;
          }
          sendBtn.disabled = true;
          try {
            const res = await apiFetch("/auth/otp/request", {
              method: "POST",
              body: JSON.stringify({ channel, identifier }),
            });
            const data = await res.json();
            if (!res.ok) {
              showErr(data.error || "Could not send code.");
              sendBtn.disabled = false;
              return;
            }
            showNotice(data.message || "Verification code sent.");
            if (codeGroup) codeGroup.hidden = false;
            if (codeInput) {
              if (data.dev_code) codeInput.value = data.dev_code;
              codeInput.focus();
            }
            startCooldown(data.cooldown_seconds || 60);
          } catch (e) {
            showErr("Network error. Please try again.");
            sendBtn.disabled = false;
          }
        });
      }

      if (verifyBtn && codeInput && idInput) {
        verifyBtn.addEventListener("click", async () => {
          const identifier = idInput.value.trim();
          const code = codeInput.value.trim();
          if (!/^\d{6}$/.test(code)) {
            showErr("Enter the 6-digit numeric code.");
            return;
          }
          verifyBtn.disabled = true;
          try {
            const res = await apiFetch("/auth/otp/verify", {
              method: "POST",
              body: JSON.stringify({ channel, identifier, code, next: nextUrl }),
            });
            const data = await res.json();
            if (!res.ok) {
              showErr(data.error || "Verification failed.");
              verifyBtn.disabled = false;
              return;
            }
            window.location.href = data.redirect || "/";
          } catch (e) {
            showErr("Network error. Please try again.");
            verifyBtn.disabled = false;
          }
        });
      }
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
      img.alt = item.cover_alt || item.title;
      img.className = "cover-img";
      img.loading = "lazy";
      img.decoding = "async";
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

    const footer = document.createElement("div");
    footer.className = "post-card__footer";

    const meta = document.createElement("div");
    meta.className = "post-meta";
    const avatar = document.createElement("span");
    avatar.className = "author-avatar";
    avatar.setAttribute("aria-hidden", "true");
    avatar.textContent = ((item.author && item.author.display_name) || "IN").slice(0, 2).toUpperCase();
    const author = document.createElement("span");
    author.className = "post-meta__author";
    author.textContent = item.author ? item.author.display_name : "Member";
    const dot = document.createElement("span");
    dot.className = "post-meta__dot";
    dot.textContent = "·";
    const rt = document.createElement("span");
    rt.textContent = `${item.reading_time_minutes || 1}m`;
    meta.append(avatar, author, dot, rt);

    const badges = document.createElement("div");
    badges.className = "post-badges";
    if (item.link_count > 0) {
      const lc = document.createElement("span");
      lc.className = "link-count-badge";
      lc.textContent = `↗ ${item.link_count}`;
      badges.appendChild(lc);
    }
    const bm = document.createElement("button");
    bm.type = "button";
    bm.className = "bookmark-btn js-bookmark-btn";
    bm.setAttribute("data-post-id", String(item.id));
    bm.setAttribute("aria-label", "Save essay to Reading List");
    bm.setAttribute("aria-pressed", "false");
    bm.textContent = "☆";
    badges.appendChild(bm);

    footer.append(meta, badges);
    article.appendChild(footer);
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
        for (let i = 0; i < 3; i += 1) {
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

        (data.items || []).forEach((item) => grid.appendChild(buildPostCard(item)));

        if (data.has_more && data.next_cursor) {
          btn.setAttribute("data-cursor", data.next_cursor);
          btn.disabled = false;
          btn.textContent = "Load more essays";
        } else {
          const wrap = document.getElementById("load-more-wrap");
          if (wrap) wrap.remove();
        }
      } catch (err) {
        toast("Could not load more essays.", "error");
        btn.disabled = false;
        btn.textContent = "Load more essays";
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

    const initialQuickActionsHTML = resultsEl.innerHTML;
    let debounceTimer = null;
    let activeIndex = -1;
    let currentItems = [];

    function bindQuickActions() {
      resultsEl.querySelectorAll(".js-cmd-toggle-theme").forEach((el) => {
        el.addEventListener("click", () => {
          toggleTheme();
          closeModal();
        });
      });
    }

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
        modeBadge.textContent = data.query_mode || "FTS";
        timeBadge.textContent = `${data.elapsed_ms ?? 0} ms`;
      }

      if (currentItems.length === 0) {
        renderEmpty(`No results for "${query}"`, "Try a different keyword or browse by topic.");
        return;
      }

      resultsEl.innerHTML = "";
      currentItems.forEach((item, idx) => {
        const link = document.createElement("a");
        link.href = `/posts/${encodeURIComponent(item.slug)}`;
        link.className = `cmd-item${idx === 0 ? " is-selected" : ""}`;
        link.setAttribute("role", "option");

        const titleRow = document.createElement("div");
        titleRow.className = "cmd-item__title";
        titleRow.textContent = item.title;

        const metaRow = document.createElement("div");
        metaRow.className = "cmd-item__meta";
        const authorName = item.author ? item.author.display_name : "Member";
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
        resultsEl.innerHTML = initialQuickActionsHTML;
        bindQuickActions();
        return;
      }
      try {
        const res = await apiFetch(`/api/posts?${new URLSearchParams({ q: trimmed, limit: "8" })}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (input.value.trim() === trimmed) renderResults(data, trimmed);
      } catch (e) {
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
      const isEditable = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (document.activeElement && document.activeElement.isContentEditable);

      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        if (backdrop.classList.contains("is-open")) closeModal();
        else openModal();
      } else if (event.key === "/" && !isEditable && !backdrop.classList.contains("is-open")) {
        event.preventDefault();
        openModal();
      } else if (event.key === "Escape" && backdrop.classList.contains("is-open")) {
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

  function initDualOtpVerify() {
    const cards = document.querySelectorAll("[data-verify-card]");
    if (cards.length === 0) return;

    cards.forEach((card) => {
      const channel = card.getAttribute("data-verify-card");
      const input = card.querySelector("[data-verify-input]");
      const submitBtn = card.querySelector("[data-verify-submit]");
      const resendBtn = card.querySelector("[data-verify-resend]");
      const errBox = card.querySelector("[data-verify-error]");
      const noticeBox = card.querySelector("[data-verify-notice]");
      const badge = card.querySelector("[data-verify-badge]");
      const controls = card.querySelector("[data-verify-controls]");
      let timer = null;

      function showErr(msg) {
        if (noticeBox) noticeBox.hidden = true;
        if (errBox) {
          errBox.textContent = msg;
          errBox.hidden = false;
        }
      }

      function showNotice(msg) {
        if (errBox) errBox.hidden = true;
        if (noticeBox) {
          noticeBox.textContent = msg;
          noticeBox.hidden = false;
        }
      }

      function startCountdown(secs) {
        if (!resendBtn) return;
        let left = Math.max(0, Number(secs) || 0);
        window.clearInterval(timer);
        if (left <= 0) {
          resendBtn.disabled = false;
          resendBtn.textContent = channel === "email" ? "Resend Email OTP" : "Resend Phone OTP";
          return;
        }
        resendBtn.disabled = true;
        resendBtn.textContent = `Resend in ${left}s`;
        timer = window.setInterval(() => {
          left -= 1;
          if (left <= 0) {
            window.clearInterval(timer);
            resendBtn.disabled = false;
            resendBtn.textContent = channel === "email" ? "Resend Email OTP" : "Resend Phone OTP";
          } else {
            resendBtn.textContent = `Resend in ${left}s`;
          }
        }, 1000);
      }

      const initialCd = Number(card.getAttribute("data-cooldown") || "0");
      if (initialCd > 0) startCountdown(initialCd);

      if (submitBtn && input) {
        submitBtn.addEventListener("click", async () => {
          const code = (input.value || "").trim();
          if (!/^\d{6}$/.test(code)) {
            showErr("Please enter the 6-digit verification code.");
            return;
          }
          const origLabel = submitBtn.textContent;
          submitBtn.disabled = true;
          submitBtn.textContent = "Verifying...";
          try {
            const res = await apiFetch(`/register/verify/${channel}`, {
              method: "POST",
              body: JSON.stringify({ code }),
            });
            const data = await res.json();
            if (!res.ok) {
              showErr(data.error || "Verification failed.");
              return;
            }
            card.classList.add("is-verified");
            if (badge) badge.hidden = false;
            if (controls) controls.hidden = true;
            if (errBox) errBox.hidden = true;
            if (noticeBox) {
              noticeBox.textContent = channel === "email" ? "Email verified." : "Mobile number verified.";
              noticeBox.hidden = false;
            }
            if (data.complete && data.redirect) {
              toast("Account verified! Signing you in...", "success");
              window.setTimeout(() => { window.location.href = data.redirect; }, 450);
            }
          } catch (e) {
            showErr("Network error. Please try again.");
          } finally {
            submitBtn.disabled = false;
            submitBtn.textContent = origLabel;
          }
        });
      }

      if (resendBtn) {
        resendBtn.addEventListener("click", async () => {
          resendBtn.disabled = true;
          resendBtn.textContent = "Sending...";
          try {
            const res = await apiFetch("/register/resend", {
              method: "POST",
              body: JSON.stringify({ channel }),
            });
            const data = await res.json();
            if (!res.ok) {
              showErr(data.error || "Could not resend verification code.");
              startCountdown(data.retry_after || 0);
              return;
            }
            if (data.dev_code) {
              showNotice(`Dev mock code: ${data.dev_code}`);
              if (input) input.value = data.dev_code;
            } else {
              showNotice("A fresh verification code has been sent.");
            }
            startCountdown(data.cooldown_seconds || 60);
          } catch (e) {
            showErr("Network error. Please try again.");
            startCountdown(0);
          }
        });
      }
    });
  }

  window.Inkwell = { toast, apiFetch, getCsrfToken };

  document.addEventListener("DOMContentLoaded", () => {
    initThemeToggle();
    const drawerApi = initMobileDrawer();
    initReadingProgress();
    initReaderControls();
    initArticleToc();
    initCopyCodeButtons();
    initLightbox();
    initBookmarks();
    initPasswordControls();
    initAuthTabsAndOtp();
    initDualOtpVerify();
    initLoadMore();
    initCommandPalette(drawerApi);
    initAdminDeleteModal();
  });
})();
