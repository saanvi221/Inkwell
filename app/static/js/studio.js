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
        const res = await window.Inkwell.apiFetch(`/api/posts/${pendingDeleteId}`, { method: "DELETE" });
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
  let links = [];
  try { tags = JSON.parse(appEl.getAttribute("data-initial-tags") || "[]"); } catch (e) { tags = []; }
  try { links = JSON.parse(appEl.getAttribute("data-initial-links") || "[]"); } catch (e) { links = []; }

  const titleInput = document.getElementById("studio-title");
  const subtitleInput = document.getElementById("studio-subtitle");
  const coverInput = document.getElementById("studio-cover-url");
  const coverAltInput = document.getElementById("studio-cover-alt");
  const coverUploadBtn = document.getElementById("cover-upload-btn");
  const coverFileInput = document.getElementById("cover-file-input");
  const coverDropzone = document.getElementById("cover-dropzone");
  const coverWrap = document.getElementById("cover-preview-wrap");
  const coverImg = document.getElementById("cover-preview-img");
  const coverRemoveBtn = document.getElementById("cover-remove-btn");

  const tagListEl = document.getElementById("tag-pill-list");
  const tagInput = document.getElementById("studio-tag-input");
  const linksListEl = document.getElementById("links-list");
  const addLinkBtn = document.getElementById("add-link-btn");

  const mdInput = document.getElementById("studio-markdown");
  const inlinePhotoBtn = document.getElementById("inline-photo-btn");
  const inlineFileInput = document.getElementById("inline-file-input");
  const previewBody = document.getElementById("studio-preview-body");
  const wordStatsEl = document.getElementById("studio-word-stats");
  const saveStateEl = document.getElementById("studio-save-state");
  const statusPillEl = document.getElementById("studio-status-pill");
  const panesEl = document.getElementById("studio-panes");

  const saveDraftBtn = document.getElementById("btn-save-draft");
  const publishBtn = document.getElementById("btn-publish");
  const unpublishBtn = document.getElementById("btn-unpublish");

  function updateWordStats(readTimeOverride) {
    if (!mdInput || !wordStatsEl) return;
    const words = (mdInput.value || "").trim().match(/\b\w+\b/g) || [];
    const rt = readTimeOverride || Math.max(1, Math.ceil(words.length / 200));
    wordStatsEl.textContent = `${words.length} words · ${rt} min`;
  }

  function renderCoverPreview(url) {
    if (!coverWrap || !coverImg) return;
    const val = (url || "").trim();
    if (/^(https?:\/\/.+|\/media\/.+)/i.test(val)) {
      coverImg.src = val;
      coverWrap.hidden = false;
    } else {
      coverWrap.hidden = true;
      coverImg.src = "";
    }
  }

  async function uploadImageFile(file) {
    if (!file) return null;
    if (file.size > 5 * 1024 * 1024) {
      window.Inkwell.toast("Image exceeds 5 MB limit.", "error");
      return null;
    }
    const form = new FormData();
    form.append("image", file);
    window.Inkwell.toast("Uploading & stripping metadata...", "info", 2000);
    const res = await window.Inkwell.apiFetch("/api/media/upload", { method: "POST", body: form });
    const data = await res.json();
    if (!res.ok) {
      window.Inkwell.toast(data.error || "Upload failed.", "error");
      return null;
    }
    return data;
  }

  if (coverInput) {
    coverInput.addEventListener("input", () => renderCoverPreview(coverInput.value));
  }
  if (coverRemoveBtn && coverInput) {
    coverRemoveBtn.addEventListener("click", () => {
      coverInput.value = "";
      renderCoverPreview("");
    });
  }
  if (coverUploadBtn && coverFileInput) {
    coverUploadBtn.addEventListener("click", () => coverFileInput.click());
    coverFileInput.addEventListener("change", async () => {
      const file = coverFileInput.files && coverFileInput.files[0];
      if (!file) return;
      const uploaded = await uploadImageFile(file);
      if (uploaded && coverInput) {
        coverInput.value = uploaded.url;
        renderCoverPreview(uploaded.url);
        window.Inkwell.toast("Cover photo uploaded.", "success");
      }
      coverFileInput.value = "";
    });
  }
  if (coverDropzone && coverFileInput) {
    coverDropzone.addEventListener("click", () => coverFileInput.click());
    ["dragenter", "dragover"].forEach((evt) => {
      coverDropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        coverDropzone.classList.add("is-dragover");
      });
    });
    ["dragleave", "drop"].forEach((evt) => {
      coverDropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        coverDropzone.classList.remove("is-dragover");
      });
    });
    coverDropzone.addEventListener("drop", async (e) => {
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (!file) return;
      const uploaded = await uploadImageFile(file);
      if (uploaded && coverInput) {
        coverInput.value = uploaded.url;
        renderCoverPreview(uploaded.url);
        window.Inkwell.toast("Cover photo uploaded.", "success");
      }
    });
  }

  // Inline photo upload (button, drag-and-drop, or paste into editor)
  function insertAtCursor(snippet) {
    if (!mdInput) return;
    const start = mdInput.selectionStart;
    const end = mdInput.selectionEnd;
    mdInput.setRangeText(snippet, start, end, "end");
    mdInput.focus();
    mdInput.dispatchEvent(new Event("input"));
  }

  if (inlinePhotoBtn && inlineFileInput) {
    inlinePhotoBtn.addEventListener("click", () => inlineFileInput.click());
    inlineFileInput.addEventListener("change", async () => {
      const file = inlineFileInput.files && inlineFileInput.files[0];
      if (!file) return;
      const uploaded = await uploadImageFile(file);
      if (uploaded) {
        const alt = (file.name || "photo").replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ");
        insertAtCursor(`\n![${alt}](${uploaded.url})\n`);
        window.Inkwell.toast("Photo inserted.", "success");
      }
      inlineFileInput.value = "";
    });
  }

  if (mdInput) {
    mdInput.addEventListener("dragover", (e) => e.preventDefault());
    mdInput.addEventListener("drop", async (e) => {
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (!file || !file.type.startsWith("image/")) return;
      e.preventDefault();
      const uploaded = await uploadImageFile(file);
      if (uploaded) insertAtCursor(`\n![uploaded photo](${uploaded.url})\n`);
    });
    mdInput.addEventListener("paste", async (e) => {
      const items = (e.clipboardData && e.clipboardData.items) || [];
      for (const item of items) {
        if (item.type && item.type.startsWith("image/")) {
          e.preventDefault();
          const file = item.getAsFile();
          const uploaded = await uploadImageFile(file);
          if (uploaded) insertAtCursor(`\n![pasted image](${uploaded.url})\n`);
          return;
        }
      }
    });
  }

  // Tags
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

  // Live Links Builder (up to 6)
  function renderLinks() {
    if (!linksListEl) return;
    linksListEl.innerHTML = "";
    links.forEach((lnk, idx) => {
      const row = document.createElement("div");
      row.className = "link-row";

      const labelIn = document.createElement("input");
      labelIn.type = "text";
      labelIn.className = "form-input";
      labelIn.placeholder = "Label (e.g. Official Docs)";
      labelIn.maxLength = 120;
      labelIn.value = lnk.label || "";
      labelIn.addEventListener("input", () => { links[idx].label = labelIn.value; });

      const urlIn = document.createElement("input");
      urlIn.type = "url";
      urlIn.className = "form-input";
      urlIn.placeholder = "https://example.com/resource";
      urlIn.value = lnk.url || "";
      urlIn.addEventListener("input", () => { links[idx].url = urlIn.value; });

      const remBtn = document.createElement("button");
      remBtn.type = "button";
      remBtn.className = "btn btn-secondary btn-sm";
      remBtn.textContent = "Remove";
      remBtn.addEventListener("click", () => {
        links.splice(idx, 1);
        renderLinks();
      });

      row.append(labelIn, urlIn, remBtn);
      linksListEl.appendChild(row);
    });
    if (addLinkBtn) addLinkBtn.disabled = links.length >= 6;
  }

  if (addLinkBtn) {
    addLinkBtn.addEventListener("click", () => {
      if (links.length >= 6) return;
      links.push({ label: "", url: "" });
      renderLinks();
    });
  }

  // Mobile tabs
  document.querySelectorAll("[data-studio-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.getAttribute("data-studio-tab");
      if (panesEl) panesEl.setAttribute("data-active-tab", target);
      document.querySelectorAll("[data-studio-tab]").forEach((b) => {
        b.classList.toggle("is-active", b === btn);
      });
    });
  });

  // Markdown Toolbar
  function wrapSelection(prefix, suffix = "", placeholder = "text") {
    if (!mdInput) return;
    const start = mdInput.selectionStart;
    const end = mdInput.selectionEnd;
    const selected = mdInput.value.slice(start, end) || placeholder;
    mdInput.setRangeText(`${prefix}${selected}${suffix}`, start, end, "select");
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

  // Live Preview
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
      updateWordStats(data.reading_time_minutes);
    } catch (e) {}
  }

  if (mdInput) {
    mdInput.addEventListener("input", () => {
      if (saveStateEl) saveStateEl.textContent = "Unsaved changes · Ctrl+S";
      updateWordStats();
      window.clearTimeout(previewTimer);
      previewTimer = window.setTimeout(updatePreview, 350);
    });
  }

  async function savePost(targetStatus) {
    const payload = {
      title: titleInput ? titleInput.value.trim() : "",
      subtitle: subtitleInput ? subtitleInput.value.trim() : "",
      cover_url: coverInput ? coverInput.value.trim() : "",
      cover_alt: coverAltInput ? coverAltInput.value.trim() : "",
      body_markdown: mdInput ? mdInput.value : "",
      tags,
      links: links.filter((l) => (l.url || "").trim() || (l.label || "").trim()),
      status: targetStatus,
    };

    if (saveStateEl) saveStateEl.textContent = "Saving...";
    try {
      const res = await window.Inkwell.apiFetch(postId ? `/api/posts/${postId}` : "/api/posts", {
        method: postId ? "PUT" : "POST",
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `Save failed (${res.status})`);

      const wasNew = !postId;
      postId = String(data.id);
      appEl.setAttribute("data-post-id", postId);
      appEl.setAttribute("data-post-status", data.status);

      if (statusPillEl) {
        statusPillEl.textContent = data.status;
        statusPillEl.className = `status-pill status-pill--${data.status}`;
      }
      if (saveStateEl) saveStateEl.textContent = `Saved (${data.status})`;
      window.Inkwell.toast(data.status === "published" ? "Essay published." : "Draft saved.", "success");

      if (wasNew && data.edit_url) {
        window.history.replaceState({}, "", data.edit_url);
      }
    } catch (err) {
      if (saveStateEl) saveStateEl.textContent = "Save failed";
      window.Inkwell.toast(err.message || "Could not save essay.", "error");
    }
  }

  if (saveDraftBtn) saveDraftBtn.addEventListener("click", () => savePost("draft"));
  if (publishBtn) publishBtn.addEventListener("click", () => savePost("published"));
  if (unpublishBtn) unpublishBtn.addEventListener("click", () => savePost("draft"));

  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      savePost(appEl.getAttribute("data-post-status") || "draft");
    }
  });

  renderTags();
  renderLinks();
  updateWordStats();
})();
