(() => {
  const MAX_RECORDS = 5;
  const records = [];

  function initPill() {
    const pill = document.getElementById("telemetry-pill");
    const toggleBtn = document.getElementById("telemetry-toggle");
    const panel = document.getElementById("telemetry-panel");
    const listEl = document.getElementById("telemetry-list");
    const summaryEl = document.getElementById("telemetry-summary");
    if (!pill || !toggleBtn || !panel || !listEl || !summaryEl) return;

    function render() {
      if (records.length === 0) {
        summaryEl.textContent = `Backend: ${pill.dataset.cacheBackend || "simple"}`;
        return;
      }
      const latest = records[0];
      summaryEl.textContent = `${latest.cache} · ${latest.ms}ms`;
      listEl.innerHTML = "";
      records.forEach((rec) => {
        const row = document.createElement("div");
        row.className = "telemetry-row";

        const pathSpan = document.createElement("span");
        pathSpan.className = "telemetry-row__path";
        pathSpan.textContent = rec.path;

        const metaSpan = document.createElement("span");
        metaSpan.className = "telemetry-row__meta";
        metaSpan.textContent = `${rec.cache} · ${rec.mode} · ${rec.ms}ms`;

        row.append(pathSpan, metaSpan);
        listEl.appendChild(row);
      });
    }

    toggleBtn.addEventListener("click", () => {
      const expanded = pill.classList.toggle("is-expanded");
      panel.hidden = !expanded;
      toggleBtn.setAttribute("aria-expanded", String(expanded));
    });

    window.InkwellTelemetry = {
      recordResponse(url, response) {
        const cache = response.headers.get("X-Cache") || "BYPASS";
        const ms = response.headers.get("X-Response-Time-Ms") || "0.00";
        const mode = response.headers.get("X-Query-Mode") || "NONE";
        let shortPath = url;
        try {
          const parsed = new URL(url, window.location.origin);
          shortPath = parsed.pathname + (parsed.search ? "?..." : "");
        } catch (e) {
          shortPath = String(url);
        }
        records.unshift({ path: shortPath, cache, ms, mode });
        if (records.length > MAX_RECORDS) records.length = MAX_RECORDS;
        render();
      },
    };

    render();
  }

  document.addEventListener("DOMContentLoaded", initPill);
})();
