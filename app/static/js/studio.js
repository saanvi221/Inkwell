(() => {
  const appEl = document.getElementById("studio-app");
  const deleteBackdrop = document.getElementById("delete-modal-backdrop");
  const deleteCancel = document.getElementById("delete-modal-cancel");
  const deleteConfirm = document.getElementById("delete-modal-confirm");
  const deleteMsg = document.getElementById("delete-modal-message");

  let pendingDeleteId = null;

  function openDeleteModal(postId, title) {
    if (!deleteBackdrop) return;
    pendingDeleteId = postId;
    if (deleteMsg) {
      deleteMsg.textContent = `Delete "${title}" permanently? This also invalidates cached feeds.`;
    }
    deleteBackdrop.classList.add("is-open");
    deleteBackdrop.setAttribute("aria-hidden", "false");
  }

  function closeDeleteModal() {
    if (!deleteBackdrop) return;
    pendingDeleteId = null;
    deleteBackdrop.classList.remove("is-open");
    deleteBackdrop.setAttribute("aria-hidden", "true");
  }

  document.querySelectorAll(".js-delete-post").forEach((btn) => {
    btn.addEventListener("click", () => {
      openDeleteModal(btn.getAttribute("data-post-id"), btn.getAttribute("data-post-title") || "essay");
    });
  });

  if (deleteCancel) deleteCancel.addEventListener("click", closeDeleteModal);
  if (deleteBackdrop) {
    deleteBackdrop.addEventListener("click", (event) => {
      if (event.target === deleteBackdrop) closeDeleteModal();
    });
  }

  if (deleteConfirm) {
    deleteConfirm.addEventListener("click", async () => {
      if (!pendingDeleteId) return;
      deleteConfirm.disabled = true;
      try {
        const res = await window.Inkwell.apiFetch(`/api/posts/${pendingDeleteId}`, {
          method: "DELETE",
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Delete failed");

        const row = document.querySelector(`tr[data-post-row="${pendingDeleteId}"]`);
        if (row) {
          row.remove();
          window.Inkwell.toast("Essay deleted.", "info");
          closeDeleteModal();
        } else {
          window.location.href = "/studio";
        }
      } catch (err) {
        window.Inkwell.toast(err.message || "Could not delete essay.", "error");
      } finally {
        deleteConfirm.disabled = false;
      }
    });
  }

  if (!appEl) return;

  let postId = appEl.getAttribute("data-post-id") || "";
  let tags = [];
  try {
    tags = JSON.parse(appEl.getAttribute("data-initial-tags") || "[]");
  } catch (e) {
    tags = [];
  }

  const titleInput = document.getElementById("studio-title");
  const subtitleInput = document.getElementById("studio-subtitle");
  const coverInput = document.getElementById("studio-cover-url");
  const coverWrap = document.getElementById("cover-preview-wrap");
  const coverImg = document.getElementById("cover-preview-img");
  const tagListEl = document.getElementById("tag-pill-list");
  const tagInput = document.getElementById("studio-tag-input");
  const mdInput = document.getElementById("studio-markdown");
  const previewBody = document.getElementById("studio-preview-body");
  const readTimeEl = document.getElementById("studio-read-time");
  const saveStateEl = document.getElementById("studio-save-state");
  const statusPillEl = document.getElementById("studio-status-pill");
  const panesEl = document.getElementById("studio-panes");

  const saveDraftBtn = document.getElementById("btn-save-draft");
  const publishBtn = document.getElementById("btn-publish");
  const unpublishBtn = document.getElementById("btn-unpublish");

  function renderTags() {
    if (!tagListEl) return;
    tagListEl.innerHTML = "";
    tags.forEach((tag, idx) => {
      const pill = document.createElement("span");
      pill.className = "tag-pill-item";
      const label = document.createElement("span");
      label.textContent = tag;
      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "tag-pill-remove";
      removeBtn.setAttribute("aria-label", `Remove tag ${tag}`);
      removeBtn.textContent = "×";
      removeBtn.addEventListener("click", () => {
        tags.splice(idx, 1);
        renderTags();
      });
      pill.append(label, removeBtn);
      tagListEl.appendChild(pill);
    });
  }

  function addTag(raw) {
    const clean = (raw || "").replace(/,/g, "").trim();
    if (!clean) return;
    if (!tags.some((t) => t.toLowerCase() === clean.toLowerCase()) && tags.length < 8) {
      tags.push(clean);
      renderTags();
    }
  }

  if (tagInput) {
    tagInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === ",") {
        event.preventDefault();
        addTag(tagInput.value);
        tagInput.value = "";
      } else if (event.key === "Backspace" && !tagInput.value && tags.length > 0) {
        tags.pop();
        renderTags();
      }
    });
    tagInput.addEventListener("blur", () => {
      if (tagInput.value.trim()) {
        addTag(tagInput.value);
        tagInput.value = "";
      }
    });
  }

  if (coverInput && coverWrap && coverImg) {
    coverInput.addEventListener("input", () => {
      const val = coverInput.value.trim();
      if (/^https?:\/\/.+/i.test(val)) {
        coverImg.src = val;
        coverWrap.hidden = false;
      } else {
        coverWrap.hidden = true;
      }
    });
  }

  document.querySelectorAll("[data-studio-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.getAttribute("data-studio-tab");
      if (panesEl) panesEl.setAttribute("data-active-tab", target);
      document.querySelectorAll("[data-studio-tab]").forEach((b) => {
        b.classList.toggle("is-active", b === btn);
      });
    });
  });

  function wrapSelection(prefix, suffix = "", placeholder = "text") {
    if (!mdInput) return;
    const start = mdInput.selectionStart;
    const end = mdInput.selectionEnd;
    const selected = mdInput.value.slice(start, end) || placeholder;
    const replacement = `${prefix}${selected}${suffix}`;
    mdInput.setRangeText(replacement, start, end, "select");
    mdInput.focus();
    mdInput.dispatchEvent(new Event("input"));
  }

  document.querySelectorAll("[data-md]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const kind = btn.getAttribute("data-md");
      if (kind === "h2") wrapSelection("## ", "", "Section heading");
      else if (kind === "bold") wrapSelection("**", "**", "bold text");
      else if (kind === "italic") wrapSelection("*", "*", "italic text");
      else if (kind === "code") wrapSelection("\n```python\n", "\n```\n", "# code");
      else if (kind === "quote") wrapSelection("> ", "", "Quoted insight");
      else if (kind === "list") wrapSelection("- ", "", "List item");
      else if (kind === "link") wrapSelection("[", "](https://example.com)", "link text");
    });
  });

  let previewTimer = null;
  async function updatePreview() {
    if (!mdInput || !previewBody) return;
    try {
      const res = await window.Inkwell.apiFetch("/api/preview", {
        method: "POST",
        body: JSON.stringify({ markdown: mdInput.value }),
      });
      if (!res.ok) return;
      const data = await res.json();
      previewBody.innerHTML = data.html || '<p class="preview-placeholder">Empty preview.</p>';
      if (readTimeEl) readTimeEl.textContent = `${data.reading_time_minutes || 1} min read`;
    } catch (e) {
      // keep existing preview
    }
  }

  if (mdInput) {
    mdInput.addEventListener("input", () => {
      if (saveStateEl) saveStateEl.textContent = "Unsaved changes · Ctrl+S";
      window.clearTimeout(previewTimer);
      previewTimer = window.setTimeout(updatePreview, 350);
    });
  }

  async function savePost(targetStatus) {
    const title = titleInput ? titleInput.value.trim() : "";
    const subtitle = subtitleInput ? subtitleInput.value.trim() : "";
    const coverUrl = coverInput ? coverInput.value.trim() : "";
    const bodyMarkdown = mdInput ? mdInput.value : "";

    if (saveStateEl) saveStateEl.textContent = "Saving...";
    try {
      const endpoint = postId ? `/api/posts/${postId}` : "/api/posts";
      const method = postId ? "PUT" : "POST";
      const res = await window.Inkwell.apiFetch(endpoint, {
        method,
        body: JSON.stringify({
          title,
          subtitle,
          cover_url: coverUrl,
          body_markdown: bodyMarkdown,
          tags,
          status: targetStatus,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.error || `Save failed (${res.status})`);
      }

      const wasNew = !postId;
      postId = String(data.id);
      appEl.setAttribute("data-post-id", postId);
      appEl.setAttribute("data-post-status", data.status);

      if (statusPillEl) {
        statusPillEl.textContent = data.status;
        statusPillEl.className = `status-pill status-pill--${data.status}`;
      }
      if (saveStateEl) saveStateEl.textContent = `Saved (${data.status})`;
      window.Inkwell.toast(
        data.status === "published" ? "Essay published." : "Draft saved.",
        "success"
      );

      if (wasNew && data.edit_url) {
        window.history.replaceState({}, "", data.edit_url);
      }
    } catch (err) {
      if (saveStateEl) saveStateEl.textContent = "Save failed";
      window.Inkwell.toast(err.message || "Could not save essay.", "error");
    }
  }

  if (saveDraftBtn) {
    saveDraftBtn.addEventListener("click", () => savePost("draft"));
  }
  if (publishBtn) {
    publishBtn.addEventListener("click", () => savePost("published"));
  }
  if (unpublishBtn) {
    unpublishBtn.addEventListener("click", () => savePost("draft"));
  }

  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      const activeStatus = appEl.getAttribute("data-post-status") || "draft";
      savePost(activeStatus);
    }
  });

  renderTags();
})();
