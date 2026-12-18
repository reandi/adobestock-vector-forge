/* AdobeStock Vector Forge — Vanilla JS Dashboard Controller */
(() => {
  "use strict";

  const state = {
    adobeCategories: {},
    activeJobId: null,
    eventSource: null,
    currentGalleryFilter: "pending",
    assets: [],
    ipBlacklistData: null,
  };

  // ------------------------------------------------------------------
  // Helpers
  // ------------------------------------------------------------------
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toast(msg, type = "info") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    $("#toastContainer").appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const text = await res.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { detail: text };
    }
    if (!res.ok) {
      throw new Error(data.detail || `HTTP ${res.status}`);
    }
    return data;
  }

  function updateStatsUI(stats) {
    if (!stats) return;
    $("#statPending").textContent = stats.pending ?? 0;
    $("#statApproved").textContent = stats.approved ?? 0;
    $("#statExported").textContent = stats.exported ?? 0;
    $("#statBlacklist").textContent = stats.blacklisted_hashes ?? 0;
    $("#tabGalleryCount").textContent = (stats.pending ?? 0) + (stats.approved ?? 0);
    $("#tabExportCount").textContent = stats.approved ?? 0;
  }

  function appendLog(msg, level = "info", timeStr = null) {
    const box = $("#logConsole");
    const div = document.createElement("div");
    div.className = `log-line ${level}`;
    const t = timeStr || new Date().toTimeString().slice(0, 8);
    div.textContent = `[${t}] ${msg}`;
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
  }

  // ------------------------------------------------------------------
  // Theme Switcher & Tabs
  // ------------------------------------------------------------------
  function initTheme() {
    const saved = localStorage.getItem("asvf_theme") || "dark";
    document.documentElement.setAttribute("data-theme", saved);
    $("#themeToggle").textContent = saved === "dark" ? "Light Mode" : "Dark Mode";
    $("#themeToggle").addEventListener("click", () => {
      const cur = document.documentElement.getAttribute("data-theme");
      const next = cur === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      localStorage.setItem("asvf_theme", next);
      $("#themeToggle").textContent = next === "dark" ? "Light Mode" : "Dark Mode";
    });
  }

  function initTabs() {
    $$(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.tab;
        $$(".tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
        $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${target}`));

        if (target === "gallery") loadGallery();
        if (target === "export") loadExports();
        if (target === "settings") {
          loadSettings();
          loadIPBlacklist();
          loadPermanentBlacklist();
        }
      });
    });
  }

  // ------------------------------------------------------------------
  // System Status & Calendar
  // ------------------------------------------------------------------
  async function loadSystemStatus() {
    const data = await api("/api/system/status");
    state.adobeCategories = data.adobe_categories || {};
    updateStatsUI(data.stats);

    const inkBadge = $("#inkscapeBadge");
    if (data.inkscape_available) {
      inkBadge.className = "badge badge-ok";
      inkBadge.textContent = "Inkscape CLI: Ready";
      inkBadge.title = data.inkscape_info;
    } else {
      inkBadge.className = "badge badge-warn";
      inkBadge.textContent = "Inkscape CLI: Missing";
      inkBadge.title = data.inkscape_info;
    }

    const keyBadge = $("#apiKeyStatusBadge");
    const s = data.settings || {};
    if (s.ai_provider === "gemini" && s.gemini_api_key_set) {
      keyBadge.className = "badge badge-ok";
      keyBadge.textContent = `Gemini Ready (${s.gemini_model})`;
    } else if (s.ai_provider === "openai_compatible" && s.openai_compat_base_url) {
      keyBadge.className = "badge badge-ok";
      keyBadge.textContent = `Custom AI (${s.openai_compat_model})`;
    } else {
      keyBadge.className = "badge badge-warn";
      keyBadge.textContent = "API Key Belum Diisi (Mode B Lokal Aktif)";
    }
  }

  async function loadCalendar() {
    const data = await api("/api/calendar");
    const sch = data.schedule;
    $("#calendarRefDate").textContent = `Hari ini: ${sch.reference_date}`;
    $("#leadWindowDates").textContent = `${sch.lead_window_start} s/d ${sch.lead_window_end} (+${sch.min_days}..+${sch.max_days} hari)`;

    const activeBox = $("#activeSeasonList");
    const targets = sch.recommended_seasonal_targets || [];
    if (!targets.length) {
      activeBox.innerHTML = `<div class="muted">Tidak ada event musiman terdeteksi.</div>`;
    } else {
      activeBox.innerHTML = targets
        .map(
          (ev) => `
          <div class="season-item ${ev.in_lead_window ? "in-window" : ""}">
            <div>
              <strong>${esc(ev.name)}</strong>
              <div class="muted">Hari H: ${esc(ev.event_date)} &bull; Kategori Adobe #${ev.adobe_category_id}</div>
            </div>
            <span class="badge ${ev.in_lead_window ? "badge-ok" : "badge-warn"}">
              H-${ev.days_until} hari ${ev.in_lead_window ? "(Jendela Ideal)" : "(Target Terdekat)"}
            </span>
          </div>`
        )
        .join("");
    }

    const allBox = $("#allSeasonList");
    allBox.innerHTML = (sch.all_upcoming_events || [])
      .map(
        (ev) => `
        <div class="season-mini">
          <strong>${esc(ev.name)}</strong><br/>
          <span class="muted">${esc(ev.event_date)} (H-${ev.days_until})</span>
        </div>`
      )
      .join("");

    // Populate Style Filter Chips once
    const styleChips = $("#styleChips");
    if (styleChips.children.length === 0) {
      const styles = (data.dimensions && data.dimensions.vector_styles) || [];
      styleChips.innerHTML = styles
        .map(
          (st) => `
          <label class="chip" title="${esc(st.description)}">
            <input type="checkbox" value="${esc(st.id)}" /> ${esc(st.label)}
          </label>`
        )
        .join("");
    }
  }

  // ------------------------------------------------------------------
  // Tab 1: Batch Generation & SSE Real-Time Progress
  // ------------------------------------------------------------------
  function updateJobTelemetry(job) {
    if (!job) return;
    const pct = job.total_requested > 0
      ? Math.min(100, Math.round((job.completed_count / job.total_requested) * 100))
      : 0;
    $("#progressBar").style.width = `${pct}%`;
    $("#metricProcessed").textContent = `${job.completed_count} / ${job.total_requested}`;
    $("#metricAccepted").textContent = job.accepted_count ?? 0;
    $("#metricDup").textContent = job.rejected_duplicate_count ?? 0;
    $("#metricInvalid").textContent = job.rejected_invalid_count ?? 0;

    const badge = $("#jobStatusBadge");
    badge.textContent = `${job.status.toUpperCase()} (${pct}%)`;
    badge.className = "badge " + (
      job.status === "completed" ? "badge-ok"
      : job.status === "failed" ? "badge-err"
      : job.status === "running" ? "badge-info"
      : "badge-warn"
    );
  }

  function attachJobStream(jobId) {
    if (state.eventSource) {
      state.eventSource.close();
      state.eventSource = null;
    }
    state.activeJobId = jobId;
    $("#startBatchBtn").disabled = true;
    $("#cancelBatchBtn").disabled = false;

    const es = new EventSource(`/api/jobs/${jobId}/stream`);
    state.eventSource = es;

    es.onmessage = (evt) => {
      try {
        const data = JSON.parse(evt.data);
        if (data.job) updateJobTelemetry(data.job);
        if (data.message) appendLog(data.message, data.level || "info", data.time);
        if (data.type === "done") {
          es.close();
          state.eventSource = null;
          $("#startBatchBtn").disabled = false;
          $("#cancelBatchBtn").disabled = true;
          loadSystemStatus();
          toast("Batch produksi selesai! Cek hasil di tab Galeri Kurasi.", "ok");
        }
      } catch (err) {
        console.error("SSE parse error", err);
      }
    };

    es.onerror = async () => {
      es.close();
      state.eventSource = null;
      // Fallback status check if stream interrupted
      try {
        const res = await api(`/api/jobs/${jobId}`);
        updateJobTelemetry(res.job);
      } catch {}
      $("#startBatchBtn").disabled = false;
      $("#cancelBatchBtn").disabled = true;
      loadSystemStatus();
    };
  }

  function initBatchForm() {
    const slider = $("#evergreenRatio");
    slider.addEventListener("input", () => {
      const ev = Number(slider.value);
      $("#ratioReadout").textContent = `${ev}% Evergreen / ${100 - ev}% Musiman`;
    });

    $("#batchForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const count = Number($("#batchCount").value || 10);
      const evergreen_ratio = Number($("#evergreenRatio").value || 70);
      const mode = $("#genMode").value;
      const aspect_ratios = $$("#ratioChips input:checked").map((i) => i.value);
      const styles = $$("#styleChips input:checked").map((i) => i.value);

      if (!aspect_ratios.length) {
        toast("Pilih minimal 1 rasio aspek artboard.", "warn");
        return;
      }

      $("#logConsole").innerHTML = "";
      appendLog("Mengirim permintaan batch ke server...", "info");

      try {
        const res = await api("/api/jobs/start", {
          method: "POST",
          body: JSON.stringify({ count, evergreen_ratio, mode, aspect_ratios, styles }),
        });
        updateJobTelemetry(res.job);
        attachJobStream(res.job.id);
      } catch (err) {
        toast(`Gagal memulai batch: ${err.message}`, "err");
        appendLog(err.message, "error");
      }
    });

    $("#cancelBatchBtn").addEventListener("click", async () => {
      if (!state.activeJobId) return;
      try {
        await api(`/api/jobs/${state.activeJobId}/cancel`, { method: "POST" });
        toast("Sinyal pembatalan batch dikirim.", "warn");
      } catch (err) {
        toast(err.message, "err");
      }
    });
  }

  // ------------------------------------------------------------------
  // Tab 2: Curation Gallery & Lightbox
  // ------------------------------------------------------------------
  function buildCategoryOptions(selectedId) {
    return Object.entries(state.adobeCategories)
      .map(([id, name]) => `<option value="${id}" ${Number(id) === Number(selectedId) ? "selected" : ""}>${id} — ${esc(name)}</option>`)
      .join("");
  }

  async function loadGallery() {
    const grid = $("#galleryGrid");
    grid.innerHTML = `<div class="muted">Memuat aset galeri...</div>`;
    try {
      const data = await api(`/api/assets?status=${encodeURIComponent(state.currentGalleryFilter)}`);
      state.assets = data.assets || [];
      updateStatsUI(data.stats);

      if (!state.assets.length) {
        grid.innerHTML = `<div class="card muted">Belum ada aset pada filter "${esc(state.currentGalleryFilter)}". Mulai produksi di tab Generator &amp; Kalender.</div>`;
        return;
      }

      grid.innerHTML = state.assets
        .map((a) => {
          const val = a.validation || {};
          const kwStr = (a.keywords || []).join(", ");
          const kwCount = (a.keywords || []).length;
          const locked = a.status === "exported";
          const sizeKb = ((a.file_size_bytes || 0) / 1024).toFixed(1);
          const catName = state.adobeCategories[a.adobe_category_id] || "";
          return `
            <article class="asset-card" data-id="${esc(a.id)}">
              <div class="asset-preview-wrap bg-checker" data-zoom-id="${esc(a.id)}" title="Klik untuk Zoom &amp; Cek Tepi">
                <img src="/api/assets/${esc(a.id)}/svg?v=${encodeURIComponent(a.updated_at)}" alt="${esc(a.title)}" loading="lazy" />
                <span class="asset-status-tag ${esc(a.status)}">${esc(a.status)}</span>
              </div>
              <div class="asset-body">
                <div class="badge-row">
                  <span class="badge ${val.rgb_clean ? "badge-ok" : "badge-err"}">RGB Hex OK</span>
                  <span class="badge badge-info">${a.path_count} Paths</span>
                  <span class="badge ${val.no_text && val.no_raster_or_filters ? "badge-ok" : "badge-err"}">Bebas Teks/Raster</span>
                  <span class="badge badge-ok" title="Min Hamming Distance vs DB &amp; Blacklist">pHash &Delta;${a.min_hamming_distance}</span>
                  <span class="badge">${esc(a.aspect_ratio)} &bull; ${sizeKb} KB</span>
                  <span class="badge">${a.theme_type === "seasonal" ? "Seasonal: " + esc(a.season_event) : "Evergreen"}</span>
                </div>

                <div class="meta-editor">
                  <label>
                    <span>Title (Bahasa Inggris, maks 190 karakter)</span>
                    <span class="title-counter">${a.title.length}/190</span>
                  </label>
                  <input type="text" class="edit-title" value="${esc(a.title)}" maxlength="190" ${locked ? "disabled" : ""} />

                  <label>
                    <span>Keywords (30–45 kata kunci, Top-10 terpenting di awal)</span>
                    <span class="kw-counter ${kwCount < 30 || kwCount > 45 ? "badge-err" : ""}">${kwCount} keywords</span>
                  </label>
                  <textarea class="edit-keywords" rows="3" ${locked ? "disabled" : ""}>${esc(kwStr)}</textarea>

                  <label><span>Kategori Resmi Adobe Stock (#${a.adobe_category_id} ${esc(catName)})</span></label>
                  <select class="edit-category" ${locked ? "disabled" : ""}>
                    ${buildCategoryOptions(a.adobe_category_id)}
                  </select>
                </div>

                <div class="asset-actions">
                  ${
                    locked
                      ? `<span class="badge badge-info">Terkunci (Sudah Diekspor)</span>`
                      : `
                        <button class="btn btn-sm btn-ghost btn-save-meta">Simpan Meta</button>
                        <button class="btn btn-sm btn-success btn-approve">${a.status === "approved" ? "Approved" : "Approve"}</button>
                        <button class="btn btn-sm btn-warn btn-regen">Regenerate</button>
                        <button class="btn btn-sm btn-danger btn-reject">Reject &amp; Blacklist</button>
                      `
                  }
                </div>
              </div>
            </article>`;
        })
        .join("");

      bindGalleryCardEvents();
    } catch (err) {
      grid.innerHTML = `<div class="card muted">Error memuat galeri: ${esc(err.message)}</div>`;
    }
  }

  function bindGalleryCardEvents() {
    $$(".asset-preview-wrap[data-zoom-id]").forEach((el) => {
      el.addEventListener("click", () => {
        const asset = state.assets.find((x) => x.id === el.dataset.zoomId);
        if (asset) openLightbox(asset);
      });
    });

    $$(".asset-card").forEach((card) => {
      const id = card.dataset.id;
      const titleInput = card.querySelector(".edit-title");
      const kwInput = card.querySelector(".edit-keywords");
      const catSelect = card.querySelector(".edit-category");
      const titleCounter = card.querySelector(".title-counter");
      const kwCounter = card.querySelector(".kw-counter");

      titleInput?.addEventListener("input", () => {
        titleCounter.textContent = `${titleInput.value.length}/190`;
      });
      kwInput?.addEventListener("input", () => {
        const list = kwInput.value.split(",").map((s) => s.trim()).filter(Boolean);
        kwCounter.textContent = `${list.length} keywords`;
      });

      const saveMetadata = async () => {
        const keywords = kwInput.value.split(",").map((s) => s.trim()).filter(Boolean);
        await api(`/api/assets/${id}`, {
          method: "PATCH",
          body: JSON.stringify({
            title: titleInput.value.trim(),
            keywords,
            adobe_category_id: Number(catSelect.value),
          }),
        });
      };

      card.querySelector(".btn-save-meta")?.addEventListener("click", async () => {
        try {
          await saveMetadata();
          toast("Metadata berhasil disimpan & tervalidasi IP-clean.", "ok");
        } catch (err) {
          toast(err.message, "err");
        }
      });

      card.querySelector(".btn-approve")?.addEventListener("click", async () => {
        try {
          await saveMetadata();
          const res = await api(`/api/assets/${id}/approve`, { method: "POST" });
          updateStatsUI(res.stats);
          toast("Aset di-Approve dan siap diekspor!", "ok");
          loadGallery();
        } catch (err) {
          toast(err.message, "err");
        }
      });

      card.querySelector(".btn-regen")?.addEventListener("click", async (e) => {
        const btn = e.currentTarget;
        btn.disabled = true;
        btn.textContent = "Forging...";
        try {
          const res = await api(`/api/assets/${id}/regenerate`, { method: "POST" });
          updateStatsUI(res.stats);
          toast("Konsep lama di-blacklist & diganti aset unik baru!", "ok");
          loadGallery();
        } catch (err) {
          toast(`Regenerate gagal: ${err.message}`, "err");
          btn.disabled = false;
          btn.textContent = "Regenerate";
        }
      });

      card.querySelector(".btn-reject")?.addEventListener("click", async () => {
        try {
          const res = await api(`/api/assets/${id}/reject`, { method: "POST" });
          updateStatsUI(res.stats);
          toast("Aset dihapus & hash dikunci permanen di blacklist.", "warn");
          card.remove();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });
  }

  function openLightbox(asset) {
    $("#lightboxTitle").textContent = `${asset.title} (${asset.svg_width}×${asset.svg_height})`;
    $("#lightboxImg").src = `/api/assets/${asset.id}/svg?t=${Date.now()}`;
    $("#lightboxMeta").innerHTML = `
      <span>Style: <strong>${esc(asset.style)}</strong></span>
      <span>Komposisi: <strong>${esc(asset.composition)}</strong></span>
      <span>Palet: <strong>${esc(asset.palette_name)}</strong></span>
      <span>pHash: <code>${esc(asset.phash)}</code></span>
      <span>dHash: <code>${esc(asset.dhash)}</code></span>
    `;
    $("#lightboxModal").classList.remove("hidden");
  }

  function initLightbox() {
    const close = () => $("#lightboxModal").classList.add("hidden");
    $("#lightboxClose").addEventListener("click", close);
    $("#lightboxBackdrop").addEventListener("click", close);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") close();
    });
    $$(".bg-opt").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$(".bg-opt").forEach((b) => b.classList.toggle("active", b === btn));
        const canvas = $("#lightboxCanvas");
        canvas.classList.remove("bg-checker", "bg-white", "bg-dark");
        canvas.classList.add(`bg-${btn.dataset.bg}`);
      });
    });
  }

  function initGalleryFilters() {
    $$(".btn-tab-filter").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$(".btn-tab-filter").forEach((b) => b.classList.toggle("active", b === btn));
        state.currentGalleryFilter = btn.dataset.status;
        loadGallery();
      });
    });
    $("#refreshGalleryBtn").addEventListener("click", loadGallery);
  }

  // ------------------------------------------------------------------
  // Tab 3: Export & Batch History
  // ------------------------------------------------------------------
  async function loadExports() {
    const data = await api("/api/exports");
    const ready = data.approved_ready || [];
    const batches = data.batches || [];

    $("#approvedReadyCount").textContent = ready.length;
    const listEl = $("#approvedList");
    if (!ready.length) {
      listEl.innerHTML = `<div class="muted">Belum ada aset berstatus Approved yang belum diekspor. Kurasi &amp; Approve aset di Tab 2 dulu.</div>`;
    } else {
      listEl.innerHTML = ready
        .map(
          (a) => `
          <div class="approved-row">
            <input type="checkbox" class="export-asset-check" value="${esc(a.id)}" checked />
            <img src="/api/assets/${esc(a.id)}/svg" alt="${esc(a.title)}" />
            <div class="approved-info">
              <div class="approved-title">${esc(a.title)}</div>
              <div class="muted">${esc(a.aspect_ratio)} &bull; Cat #${a.adobe_category_id} &bull; ${(a.keywords || []).length} kw</div>
            </div>
          </div>`
        )
        .join("");
    }

    const histEl = $("#exportHistoryList");
    if (!batches.length) {
      histEl.innerHTML = `<div class="muted">Belum ada riwayat batch ekspor.</div>`;
    } else {
      histEl.innerHTML = batches
        .map(
          (b) => `
          <div class="history-row">
            <div>
              <strong>${esc(b.batch_name)}</strong>
              <div class="muted">${esc(b.export_format.toUpperCase())} &bull; ${b.asset_count} aset &bull; ${esc(b.created_at.slice(0, 19).replace("T", " "))} UTC</div>
              <div class="muted">Folder: <code>${esc(b.output_dir)}</code></div>
            </div>
            <div class="actions-row">
              ${b.zip_path ? `<a class="btn btn-sm btn-primary" href="/api/exports/${esc(b.id)}/download/zip">ZIP</a>` : ""}
              <a class="btn btn-sm btn-ghost" href="/api/exports/${esc(b.id)}/download/csv">CSV</a>
              <a class="btn btn-sm btn-ghost" href="/api/exports/${esc(b.id)}/download/note">Note</a>
            </div>
          </div>`
        )
        .join("");
    }
  }

  function initExportForm() {
    $("#selectAllExport").addEventListener("change", (e) => {
      $$(".export-asset-check").forEach((cb) => (cb.checked = e.target.checked));
    });
    $("#refreshExportsBtn").addEventListener("click", loadExports);

    $("#exportForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const ids = $$(".export-asset-check:checked").map((cb) => cb.value);
      if (!ids.length) {
        toast("Pilih minimal 1 aset Approved untuk diekspor.", "warn");
        return;
      }
      const btn = $("#runExportBtn");
      btn.disabled = true;
      btn.textContent = "Mengekspor & Memvalidasi Integritas...";
      try {
        const res = await api("/api/exports/create", {
          method: "POST",
          body: JSON.stringify({
            export_format: $("#exportFormat").value,
            asset_ids: ids,
            create_zip: $("#createZip").checked,
            batch_label: $("#batchLabel").value.trim() || null,
          }),
        });
        updateStatsUI(res.stats);
        toast(`Ekspor selesai! Batch ${res.batch.batch_name} (${res.batch.asset_count} aset) siap diunggah.`, "ok");
        $("#batchLabel").value = "";
        loadExports();
      } catch (err) {
        toast(`Ekspor gagal: ${err.message}`, "err");
      } finally {
        btn.disabled = false;
        btn.textContent = "Ekspor Paket Adobe Stock";
      }
    });
  }

  // ------------------------------------------------------------------
  // Tab 4: Settings, IP Blacklist & Permanent Ledger
  // ------------------------------------------------------------------
  async function loadSettings() {
    const res = await api("/api/settings");
    const s = res.settings || {};
    $("#setProvider").value = s.ai_provider || "gemini";
    $("#setGeminiKey").value = s.gemini_api_key_masked || "";
    $("#geminiKeyHint").textContent = s.gemini_api_key_set
      ? `Tersimpan aman di .env (${s.gemini_api_key_masked})`
      : "Belum disetel — dapatkan gratis di https://aistudio.google.com/apikey";
    $("#setGeminiModel").value = s.gemini_model || "gemini-2.5-flash";
    $("#setRpm").value = s.ai_rpm_limit ?? 10;
    $("#setPhash").value = s.phash_threshold ?? 10;
    $("#setLeadMin").value = s.seasonal_lead_min_days ?? 60;
    $("#setLeadMax").value = s.seasonal_lead_max_days ?? 90;
    $("#setCompatUrl").value = s.openai_compat_base_url || "";
    $("#setCompatModel").value = s.openai_compat_model || "";
    $("#setCompatKey").value = s.openai_compat_api_key_set ? "****" : "";
  }

  async function loadIPBlacklist() {
    const res = await api("/api/ip-blacklist");
    state.ipBlacklistData = res.blacklist;
    $("#customBlacklistTerms").value = (res.blacklist.custom_terms || []).join(", ");
    $("#ipBlacklistJson").value = JSON.stringify(res.blacklist, null, 2);
  }

  async function loadPermanentBlacklist() {
    const res = await api("/api/permanent-blacklist");
    const body = $("#permanentBlacklistBody");
    const entries = res.entries || [];
    if (!entries.length) {
      body.innerHTML = `<tr><td colspan="5" class="muted">Belum ada hash di permanent_blacklist.</td></tr>`;
      return;
    }
    body.innerHTML = entries
      .map(
        (e) => `
        <tr>
          <td><span class="badge ${e.reason === "user_rejected" ? "badge-err" : "badge-info"}">${esc(e.reason)}</span></td>
          <td class="muted">${esc((e.concept_key || "-").slice(0, 72))}</td>
          <td><code>${esc((e.concept_hash || "").slice(0, 14))}…</code></td>
          <td><code>${esc(e.phash || "-")} / ${esc(e.dhash || "-")}</code></td>
          <td class="muted">${esc((e.created_at || "").slice(0, 19).replace("T", " "))}</td>
        </tr>`
      )
      .join("");
  }

  function initSettingsForms() {
    $("#settingsForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await api("/api/settings", {
          method: "PUT",
          body: JSON.stringify({
            ai_provider: $("#setProvider").value,
            gemini_api_key: $("#setGeminiKey").value.trim(),
            gemini_model: $("#setGeminiModel").value.trim() || "gemini-2.5-flash",
            ai_rpm_limit: Number($("#setRpm").value || 10),
            phash_threshold: Number($("#setPhash").value || 10),
            seasonal_lead_min_days: Number($("#setLeadMin").value || 60),
            seasonal_lead_max_days: Number($("#setLeadMax").value || 90),
            openai_compat_base_url: $("#setCompatUrl").value.trim(),
            openai_compat_model: $("#setCompatModel").value.trim(),
            openai_compat_api_key: $("#setCompatKey").value.trim(),
          }),
        });
        toast("Pengaturan disimpan ke .env lokal.", "ok");
        await loadSettings();
        await loadSystemStatus();
        await loadCalendar();
      } catch (err) {
        toast(`Gagal menyimpan pengaturan: ${err.message}`, "err");
      }
    });

    $("#ipTestBtn").addEventListener("click", async () => {
      const txt = $("#ipTestInput").value.trim();
      if (!txt) return;
      const res = await api("/api/ip-blacklist/test", {
        method: "POST",
        body: JSON.stringify({ text: txt }),
      });
      const out = $("#ipTestResult");
      if (res.clean) {
        out.innerHTML = `<span class="badge badge-ok">LOLOS — Tidak ditemukan pelanggaran IP/Merek</span>`;
      } else {
        const list = res.violations.map((v) => `${v.term} (${v.category})`).join(", ");
        out.innerHTML = `<span class="badge badge-err">DIBLOKIR — Terdeteksi: ${esc(list)}</span>`;
      }
    });

    $("#saveBlacklistBtn").addEventListener("click", async () => {
      try {
        const parsed = JSON.parse($("#ipBlacklistJson").value);
        const customRaw = $("#customBlacklistTerms").value;
        const customTerms = customRaw.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean);
        parsed.custom_terms = Array.from(new Set([...(parsed.custom_terms || []), ...customTerms]));
        await api("/api/ip-blacklist", {
          method: "PUT",
          body: JSON.stringify(parsed),
        });
        toast("ip_blacklist.json berhasil diperbarui & langsung aktif.", "ok");
        await loadIPBlacklist();
      } catch (err) {
        toast(`Format JSON blacklist tidak valid: ${err.message}`, "err");
      }
    });

    $("#refreshLedgerBtn").addEventListener("click", loadPermanentBlacklist);
  }

  // ------------------------------------------------------------------
  // Bootstrap
  // ------------------------------------------------------------------
  document.addEventListener("DOMContentLoaded", async () => {
    initTheme();
    initTabs();
    initBatchForm();
    initLightbox();
    initGalleryFilters();
    initExportForm();
    initSettingsForms();

    await Promise.all([loadSystemStatus(), loadCalendar()]);
  });
})();
