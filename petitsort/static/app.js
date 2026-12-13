(() => {
  const tokenMeta = document.querySelector('meta[name="petitsort-token"]');
  const TOKEN = tokenMeta ? tokenMeta.getAttribute("content") || "" : "";

  if (window.location.search.includes("token=")) {
    window.history.replaceState({}, document.title, window.location.pathname);
  }

  const $ = (id) => document.getElementById(id);
  let queueState = { items: [], folders: [] };
  let appsCache = [];
  let inspectedApp = null;
  let toastTimer = null;

  const SVG_MOON = `<svg class="ico" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M16.2 12.6A6.8 6.8 0 0 1 7.4 3.8a7 7 0 1 0 8.8 8.8Z"/></svg>`;
  const SVG_SUN = `<svg class="ico" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round"><circle cx="10" cy="10" r="3.5"/><path d="M10 2.5v1.8M10 15.7v1.8M2.5 10h1.8M15.7 10h1.8M4.7 4.7l1.3 1.3M14 14l1.3 1.3M15.3 4.7L14 6M6 14l-1.3 1.3"/></svg>`;

  function applyTheme(theme) {
    const t = theme === "dark" ? "dark" : "light";
    document.documentElement.dataset.theme = t;
    localStorage.setItem("petitsort-theme", t);
    if ($("btn-theme")) {
      $("btn-theme").innerHTML = t === "dark" ? SVG_SUN : SVG_MOON;
    }
  }
  applyTheme(localStorage.getItem("petitsort-theme") || "light");

  function showBanner(msg, kind = "ok") {
    const el = $("banner");
    if (!el) return;
    el.textContent = msg;
    el.className = `toast ${kind}`;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 4000);
  }
  if ($("banner")) {
    $("banner").addEventListener("click", () => $("banner").classList.add("hidden"));
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      ...opts,
      headers: {
        "Content-Type": "application/json",
        "X-PetitSort-Token": TOKEN,
        ...(opts.headers || {}),
      },
    });
    const data = await res.json();
    if (!res.ok || data.ok === false) {
      const msg =
        [data.error, data.hint].filter(Boolean).join(" — ") ||
        (Array.isArray(data.errors) && data.errors.length ? data.errors.join("; ") : "") ||
        (data.output ? String(data.output).slice(-200) : "") ||
        `HTTP ${res.status}`;
      throw new Error(msg);
    }
    return data;
  }

  function esc(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function fmtBytes(n) {
    const num = Number(n || 0);
    if (num < 1024) return `${num} B`;
    const units = ["KB", "MB", "GB", "TB"];
    let v = num / 1024;
    let idx = 0;
    while (v >= 1024 && idx < units.length - 1) {
      v /= 1024;
      idx++;
    }
    return `${v.toFixed(v >= 10 ? 1 : 2)} ${units[idx]}`;
  }

  function shortHome(p) {
    return String(p || "").replace(/^\/Users\/[^/]+/, "~");
  }

  function parentFolder(p) {
    const s = shortHome(p);
    const idx = s.lastIndexOf("/");
    return idx > 0 ? s.slice(0, idx) : s;
  }

  function fmtLocalTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso).slice(0, 16).replace("T", " ");
    return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
  }

  function icoFile(name) {
    const ext = String(name || "").split(".").pop().toLowerCase();
    let cls = "";
    if (ext === "pdf") {
      cls = "coral";
    } else if (["doc", "docx", "rtf", "pages", "txt", "md", "ppt", "pptx"].includes(ext)) {
      cls = "accent";
    } else if (["xls", "xlsx", "csv", "numbers"].includes(ext)) {
      cls = "mint";
    } else if (["png", "jpg", "jpeg", "webp", "heic", "svg", "gif"].includes(ext)) {
      cls = "gold";
    } else if (["mp4", "mov", "mkv", "avi", "mp3", "wav", "flac", "m4a", "dmg", "pkg", "iso", "zip", "rar", "7z", "tar", "gz", "py", "js", "ts", "json"].includes(ext)) {
      cls = "lav";
    }
    return `<div class="file-ico ${cls}" aria-hidden="true">
      <svg class="ico" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">
        <path d="M11.5 2.5H6A1.5 1.5 0 0 0 4.5 4v12A1.5 1.5 0 0 0 6 17.5h8a1.5 1.5 0 0 0 1.5-1.5V6.5L11.5 2.5Z"/>
        <path d="M11.5 2.5v4h4"/>
      </svg>
    </div>`;
  }

  function emptyPlanet(label) {
    return `<div class="empty-state">
      <svg width="44" height="44" viewBox="0 0 32 32" fill="none" opacity="0.45" aria-hidden="true">
        <defs>
          <mask id="emptyLogoCut">
            <rect width="32" height="32" fill="white"/>
            <path d="M2.5 22 Q14 13.5 29.5 9.5 Q16.5 17.5 2.5 22 Z" fill="black" stroke="black" stroke-width="2.6" stroke-linejoin="round"/>
          </mask>
        </defs>
        <circle cx="16" cy="16" r="8.2" stroke="currentColor" stroke-width="3.5" fill="none" mask="url(#emptyLogoCut)"/>
        <path d="M2.5 22 Q14 13.5 29.5 9.5 Q16.5 17.5 2.5 22 Z" fill="currentColor"/>
      </svg>
      <p>${esc(label)}</p>
    </div>`;
  }

  async function withBusy(btn, busyLabel, fn) {
    const orig = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = busyLabel;
    try {
      await fn();
    } finally {
      btn.innerHTML = orig;
      btn.disabled = false;
    }
  }

  function updateSelectedCount() {
    const checked = document.querySelectorAll(".q-check:checked").length;
    const dock = $("selection-dock");
    if (dock) dock.classList.toggle("hidden", checked === 0);
    if ($("dock-count")) $("dock-count").textContent = `${checked} selected`;
    if ($("btn-sort-selected")) {
      $("btn-sort-selected").textContent = `Sort ${checked} file${checked === 1 ? "" : "s"}`;
      $("btn-sort-selected").disabled = checked === 0;
    }
  }

  function renderQueue() {
    const { items, folders } = queueState;
    $("stat-queue").textContent = String(items.length);
    if ($("queue-meta")) $("queue-meta").textContent = `${items.length} ready`;

    if (items.length === 0) {
      $("queue-wrap").innerHTML = emptyPlanet("All clear.");
      updateSelectedCount();
      return;
    }

    $("queue-wrap").innerHTML = items.map((it, i) => {
      const opts = folders.map((f) => {
        const sel = f.path === it.suggested_dest ? "selected" : "";
        return `<option value="${esc(f.path)}" ${sel}>${esc(f.label)}</option>`;
      }).join("");
      return `<div class="list-row">
        <input type="checkbox" class="check-box q-check" data-idx="${i}" ${it.auto_checked ? "checked" : ""} aria-label="Select ${esc(it.name)}" />
        ${icoFile(it.name)}
        <div class="row-main">
          <div class="row-title" title="${esc(it.path)}">${esc(it.name)}</div>
          <div class="row-meta">
            <span class="mono-sm muted">${fmtBytes(it.size_bytes)}</span>
          </div>
        </div>
        <div class="row-dest">
          <span class="select-box">
            <select class="dest-select" data-idx="${i}" aria-label="Destination for ${esc(it.name)}">${opts}</select>
          </span>
        </div>
      </div>`;
    }).join("");

    document.querySelectorAll(".q-check").forEach((el) => {
      el.addEventListener("change", updateSelectedCount);
    });
    updateSelectedCount();
  }

  async function loadQueue() {
    if ($("queue-wrap") && queueState.items.length === 0) {
      $("queue-wrap").innerHTML = emptyPlanet("Scanning…");
    }
    try {
      const queue = await api("/api/queue");
      queueState = { items: queue.items || [], folders: queue.folders || [] };
      renderQueue();
    } catch (err) {
      if ($("queue-wrap")) {
        $("queue-wrap").innerHTML = emptyPlanet(`Queue error: ${err.message}`);
      }
      showBanner(`Queue error: ${err.message}`, "err");
    }
  }

  async function loadDashboard() {
    try {
      const queuePromise = loadQueue();
      const [status, history] = await Promise.all([
        api("/api/status"),
        api("/api/history"),
      ]);

      $("watcher-toggle").checked = Boolean(status.watcher_enabled);

      const ml = status.model || {};
      const pillMl = $("pill-ml");
      if (ml.trained) {
        const acc1 = ml.metrics?.cv_accuracy != null ? `${Math.round(ml.metrics.cv_accuracy * 100)}%` : "OK";
        const counts = ml.doc_counts || {};
        const subs = Object.keys(ml.kuliah_subfolder_counts || {}).length;
        pillMl.textContent = `ML ${acc1}`;
        pillMl.title = `Kerjaan: ${counts.Kerjaan || 0} · Kuliah: ${counts.Kuliah || 0} (${subs} subfolders)`;
      } else {
        pillMl.textContent = "ML Off";
        pillMl.title = "Retrain ML";
      }

      const drv = status.drive || {};
      const pillDrv = $("pill-drive");
      if (!drv.installed) {
        pillDrv.textContent = "Drive Off";
        pillDrv.title = "rclone missing";
      } else if (!drv.remote_configured) {
        pillDrv.textContent = "Drive Setup";
        pillDrv.title = "Run: petitsort-ctl setup-drive";
      } else {
        pillDrv.textContent = status.drive_sync_enabled ? "Drive Auto" : "Drive Ready";
        pillDrv.title = drv.remote || "";
      }

      const moves = (history.moves || []).filter((m) => !m.undone_at);
      if ($("stat-activity")) $("stat-activity").textContent = String(moves.length);
      if (moves.length === 0) {
        $("history-wrap").innerHTML = emptyPlanet("No recent moves.");
      } else {
        $("history-wrap").innerHTML = moves.map((m) => {
          const fname = (m.src_path || "").split("/").pop();
          const destFolder = parentFolder(m.dst_path);
          return `<div class="list-row">
            ${icoFile(fname)}
            <div class="row-main">
              <div class="row-title" title="${esc(m.src_path)}">${esc(fname)}</div>
              <div class="row-meta"><span class="row-sub" title="${esc(m.dst_path)}">${esc(destFolder)}</span></div>
            </div>
            <div class="row-right">
              <span class="mono-sm muted">${esc(fmtLocalTime(m.moved_at))}</span>
              <button class="btn ghost sm undo-row" type="button" data-id="${m.id}">Undo</button>
            </div>
          </div>`;
        }).join("");

        document.querySelectorAll(".undo-row").forEach((el) => {
          el.addEventListener("click", () => handleUndo(Number(el.dataset.id)));
        });
      }
      await queuePromise;
    } catch (err) {
      showBanner(`Error: ${err.message}`, "err");
    }
  }

  function renderApps() {
    const q = ($("app-search").value || "").trim().toLowerCase();
    const mode = $("app-sort").value;
    let list = appsCache.filter((a) => !q || a.name.toLowerCase().includes(q) || a.bundle_id.toLowerCase().includes(q));
    if (mode === "name") list = [...list].sort((a, b) => a.name.localeCompare(b.name));
    else list = [...list].sort((a, b) => b.size_bytes - a.size_bytes);

    if ($("apps-count")) $("apps-count").textContent = String(list.length);

    if (list.length === 0) {
      $("apps-wrap").innerHTML = emptyPlanet("No matching apps.");
      return;
    }

    $("apps-wrap").innerHTML = list.map((a) => {
      const ch = (String(a.name || "A").trim()[0] || "A").toUpperCase();
      const iconUrl = `/api/storage/app-icon?app_path=${encodeURIComponent(a.path)}`;
      const adminTag = (!a.protected && a.requires_admin) ? `<span class="tag warn">Admin</span>` : "";
      const actionBtn = a.protected
        ? `<button class="btn sm" type="button" disabled>System</button>`
        : `<button class="btn sm inspect-app" type="button" data-path="${esc(a.path)}">Inspect</button>`;
      return `<div class="list-row">
        <div class="app-avatar has-icon" data-fallback="${esc(ch)}" aria-hidden="true"><img class="app-icon-img" src="${iconUrl}" alt="" loading="lazy" /></div>
        <div class="row-main">
          <div class="row-title" title="${esc(a.path)}">${esc(a.name)} ${a.version ? `<span class="mono-sm muted">v${esc(a.version)}</span>` : ""}</div>
          <div class="row-meta"><span class="mono-sm muted">${esc(a.bundle_id || "—")}</span></div>
        </div>
        <div class="row-right">
          ${adminTag}
          <span class="mono-sm bold">${fmtBytes(a.size_bytes)}</span>
          <div class="app-action-slot">${actionBtn}</div>
        </div>
      </div>`;
    }).join("");

    document.querySelectorAll(".app-icon-img").forEach((img) => {
      img.addEventListener("error", () => {
        const box = img.parentElement;
        if (box) {
          box.classList.remove("has-icon");
          box.textContent = box.dataset.fallback || "A";
        }
      });
    });
    document.querySelectorAll(".inspect-app").forEach((btn) => {
      btn.addEventListener("click", () => inspectApp(btn.dataset.path));
    });
  }

  async function loadStorage(forceRefresh = false) {
    try {
      const q = forceRefresh ? "?fresh=1" : "";
      const [ov, appsRes] = await Promise.all([
        api(`/api/storage/overview${q}`),
        api(`/api/storage/apps${q}`),
      ]);
      const d = ov.disk;
      $("disk-summary").textContent = `${d.used_pct}% · ${fmtBytes(d.free_bytes)} free`;
      $("disk-summary").title = `${fmtBytes(d.used_bytes)} used of ${fmtBytes(d.total_bytes)}`;

      const segColors = ["#2E6BE6", "#1D9764", "#D98E1F", "#7C6CE0", "#0E9AA7", "#8A837A"];
      const folders = ov.folders || [];
      const total = Math.max(1, d.total_bytes || 1);
      const totalUsedW = Math.min(1000, Math.max(0, (Number(d.used_bytes || 0) / total) * 1000));
      let usedMeasured = 0;
      let curX = 0;
      const rects = [];
      folders.forEach((f, idx) => {
        const bytes = Math.max(0, Number(f.size_bytes || 0));
        usedMeasured += bytes;
        if (bytes > 0) {
          const w = Math.max(2, (bytes / total) * 1000);
          rects.push(`<rect x="${curX.toFixed(1)}" y="0" width="${w.toFixed(1)}" height="11" fill="${segColors[idx % 6]}" class="seg-c${idx % 6}"><title>${esc(f.label)}: ${fmtBytes(bytes)}</title></rect>`);
          curX += w + 1;
        }
      });
      const otherUsed = Math.max(0, Number(d.used_bytes || 0) - usedMeasured);
      const otherW = Math.max(0, totalUsedW - curX);
      if (otherW > 0) {
        rects.push(`<rect x="${curX.toFixed(1)}" y="0" width="${otherW.toFixed(1)}" height="11" fill="#C8C1B4" class="seg-other"><title>Other: ${fmtBytes(otherUsed)}</title></rect>`);
      }
      $("disk-segments").innerHTML = `<svg class="seg-svg" viewBox="0 0 1000 11" preserveAspectRatio="none" aria-hidden="true">${rects.join("")}</svg>`;

      $("folder-pills").innerHTML = folders.map((f, idx) =>
        `<span class="legend-item" title="${esc(f.path)}">
          <span class="legend-dot dot-${idx % 6}"></span>
          <span>${esc(f.label)}</span>
          <strong class="mono-sm">${fmtBytes(f.size_bytes)}</strong>
        </span>`
      ).join("");

      appsCache = appsRes.apps || [];
      renderApps();
    } catch (err) {
      showBanner(`Storage error: ${err.message}`, "err");
    }
  }

  function updateReclaimTotal() {
    let total = 0;
    document.querySelectorAll(".insp-check:checked").forEach((cb) => {
      total += Number(cb.dataset.size || 0);
    });
    const count = document.querySelectorAll(".insp-check:checked").length;
    $("insp-reclaim").textContent = `${count} · ${fmtBytes(total)}`;
    $("btn-trash-init").disabled = count === 0;
  }

  function closeInspector() {
    $("inspector-card").classList.add("hidden");
    $("storage-split").classList.remove("with-inspector");
  }

  async function inspectApp(appPath) {
    try {
      const res = await api(`/api/storage/inspect?app_path=${encodeURIComponent(appPath)}`);
      inspectedApp = res;
      $("inspector-card").classList.remove("hidden");
      $("storage-split").classList.add("with-inspector");
      $("insp-title").textContent = `${res.app.name} (${res.items.length})`;
      $("insp-sub").textContent = res.app.bundle_id || res.app.path;
      const warn = $("insp-warn");
      if (res.is_running) {
        warn.innerHTML = `<span>${esc(res.app.name)} is running. Quit before trashing.</span><button class="btn ghost sm" id="btn-insp-recheck" type="button">Recheck</button>`;
        warn.classList.remove("hidden");
        const rc = $("btn-insp-recheck");
        if (rc) rc.addEventListener("click", () => inspectApp(appPath));
      } else {
        warn.classList.add("hidden");
        warn.innerHTML = "";
      }
      $("btn-trash-init").classList.remove("hidden");
      $("btn-trash-confirm").classList.add("hidden");
      $("btn-trash-cancel").classList.add("hidden");

      $("insp-items").innerHTML = res.items.map((it) => `<div class="insp-row">
        <input type="checkbox" class="check-box insp-check" data-path="${esc(it.path)}" data-size="${it.size_bytes}" ${it.default_checked ? "checked" : ""} ${it.can_trash ? "" : "disabled"} />
        <div class="row-main">
          <div class="row-title" title="${esc(it.path)}">${esc(it.name)}</div>
          <div class="row-meta"><span class="row-sub" title="${esc(it.path)}">${esc(it.kind)} · ${esc(it.location)}${it.can_trash ? "" : " · Locked"}</span></div>
        </div>
        <span class="mono-sm bold">${fmtBytes(it.size_bytes)}</span>
      </div>`).join("");

      document.querySelectorAll(".insp-check").forEach((cb) => cb.addEventListener("change", updateReclaimTotal));
      updateReclaimTotal();
    } catch (err) {
      showBanner(`Inspect failed: ${err.message}`, "err");
    }
  }

  async function loadSettings() {
    try {
      const { settings } = await api("/api/settings");
      $("cfg-auto-mkdir").checked = Boolean(settings.allow_auto_create_subfolders);
      $("cfg-threshold").value = String(settings.confidence_threshold);
      $("cfg-threshold-val").textContent = Number(settings.confidence_threshold).toFixed(2);
      $("cfg-debounce").value = String(settings.debounce_sec);
      $("cfg-min-age").value = String(settings.min_age_sec);
      $("cfg-checks").value = String(settings.stability_checks);
      $("cfg-interval").value = String(settings.stability_interval_sec);
      $("cfg-kerjaan").value = settings.kerjaan_dir;
      $("cfg-screenshots").value = settings.screenshots_dir;
      $("cfg-kuliah").value = settings.kuliah_dir;
      $("cfg-installers").value = settings.installers_dir;
      $("cfg-drive-enabled").checked = Boolean(settings.drive_sync_enabled);
      $("cfg-remote").value = settings.rclone_remote;
      const r = settings.rules || {};
      for (const key of ["absensi", "kerjaan", "ai_declarations", "kuliah_forensic", "kuliah"]) {
        const inp = $(`rule-${key}`);
        if (inp) inp.value = (r[key] || []).join(", ");
      }
    } catch (err) {
      showBanner(`Settings error: ${err.message}`, "err");
    }
  }

  async function handleUndo(txId = null) {
    try {
      const res = await api("/api/undo", { method: "POST", body: JSON.stringify({ tx_id: txId }) });
      showBanner(`Restored ${(res.restored || []).length} file(s)`, "ok");
      await loadDashboard();
    } catch (err) {
      showBanner(`Undo failed: ${err.message}`, "err");
    }
  }

  function switchTab(target) {
    document.querySelectorAll(".nav-item").forEach((b) => {
      const match = b.dataset.tab === target;
      b.classList.toggle("active", match);
      b.setAttribute("aria-selected", match ? "true" : "false");
    });
    document.querySelectorAll(".view").forEach((v) => {
      v.classList.toggle("active", v.id === `tab-${target}`);
    });
    if (target === "storage") loadStorage();
    if (target === "settings") loadSettings();
  }

  if ($("btn-theme")) {
    $("btn-theme").addEventListener("click", () => {
      const cur = document.documentElement.dataset.theme === "dark" ? "dark" : "light";
      applyTheme(cur === "light" ? "dark" : "light");
    });
  }

  if ($("btn-toggle-folder")) {
    $("btn-toggle-folder").addEventListener("click", () => {
      const bar = $("new-folder-bar");
      const open = bar.classList.toggle("hidden") === false;
      if (open) $("new-folder-name").focus();
    });
  }
  if ($("btn-close-folder")) {
    $("btn-close-folder").addEventListener("click", () => $("new-folder-bar").classList.add("hidden"));
  }

  $("watcher-toggle").addEventListener("change", async (e) => {
    try {
      const res = await api("/api/watcher/toggle", { method: "POST", body: JSON.stringify({ enabled: e.target.checked }) });
      showBanner(`Auto-Sort ${res.watcher_enabled ? "enabled" : "paused"}`, "ok");
      await loadDashboard();
    } catch (err) {
      showBanner(`Toggle failed: ${err.message}`, "err");
    }
  });

  $("btn-refresh").addEventListener("click", () => withBusy($("btn-refresh"), "…", loadDashboard));

  $("btn-train").addEventListener("click", () => withBusy($("btn-train"), "…", async () => {
    try {
      const res = await api("/api/train", { method: "POST", body: "{}" });
      const acc = res.metrics?.cv_accuracy != null ? `${Math.round(res.metrics.cv_accuracy * 100)}%` : "n/a";
      showBanner(`ML trained · L1 ${acc}`, "ok");
      await loadDashboard();
    } catch (err) {
      showBanner(`Train failed: ${err.message}`, "err");
    }
  }));

  $("btn-sync").addEventListener("click", () => withBusy($("btn-sync"), "…", async () => {
    try {
      const res = await api("/api/sync", { method: "POST", body: JSON.stringify({ dry_run: false }) });
      showBanner(`Synced to ${res.remote}`, "ok");
    } catch (err) {
      showBanner(`Sync failed: ${err.message}`, "err");
    }
  }));

  $("btn-sel-all").addEventListener("click", () => {
    document.querySelectorAll(".q-check").forEach((c) => { c.checked = true; });
    updateSelectedCount();
  });
  $("btn-sel-high").addEventListener("click", () => {
    document.querySelectorAll(".q-check").forEach((c) => {
      const it = queueState.items[Number(c.dataset.idx)];
      c.checked = Boolean(it && it.auto_checked);
    });
    updateSelectedCount();
  });
  $("btn-sel-clear").addEventListener("click", () => {
    document.querySelectorAll(".q-check").forEach((c) => { c.checked = false; });
    updateSelectedCount();
  });

  $("btn-create-folder").addEventListener("click", () => withBusy($("btn-create-folder"), "…", async () => {
    const name = $("new-folder-name").value.trim();
    if (!name) return;
    try {
      const res = await api("/api/folders", {
        method: "POST",
        body: JSON.stringify({ parent_kind: $("new-folder-parent").value, name }),
      });
      $("new-folder-name").value = "";
      $("new-folder-bar").classList.add("hidden");
      queueState.folders = res.folders;
      renderQueue();
      showBanner(`Created ${res.label}`, "ok");
    } catch (err) {
      showBanner(`Create failed: ${err.message}`, "err");
    }
  }));

  $("btn-sort-selected").addEventListener("click", () => withBusy($("btn-sort-selected"), "Sorting…", async () => {
    const selections = [];
    document.querySelectorAll(".q-check:checked").forEach((cb) => {
      const idx = Number(cb.dataset.idx);
      const sel = document.querySelector(`.dest-select[data-idx="${idx}"]`);
      const it = queueState.items[idx];
      if (it && sel && sel.value) {
        selections.push({ src_path: it.path, dst_dir: sel.value, create_if_missing: true });
      }
    });
    if (selections.length === 0) return;
    try {
      const res = await api("/api/sort-selected", {
        method: "POST",
        body: JSON.stringify({ items: selections }),
      });
      showBanner(`Sorted ${(res.moved || []).length} file(s)`, "ok");
      await loadDashboard();
    } catch (err) {
      showBanner(`Sort failed: ${err.message}`, "err");
      await loadDashboard();
    }
  }));

  $("btn-undo-batch").addEventListener("click", () => handleUndo(null));
  $("btn-storage-refresh").addEventListener("click", () => withBusy($("btn-storage-refresh"), "…", () => loadStorage(true)));
  $("app-search").addEventListener("input", renderApps);
  $("app-sort").addEventListener("change", renderApps);
  $("btn-insp-close").addEventListener("click", closeInspector);

  $("btn-trash-init").addEventListener("click", () => {
    const cnt = document.querySelectorAll(".insp-check:checked").length;
    if (cnt === 0) return;
    $("btn-trash-init").classList.add("hidden");
    $("btn-trash-confirm").textContent = `Confirm (${cnt})`;
    $("btn-trash-confirm").classList.remove("hidden");
    $("btn-trash-cancel").classList.remove("hidden");
  });
  $("btn-trash-cancel").addEventListener("click", () => {
    $("btn-trash-init").classList.remove("hidden");
    $("btn-trash-confirm").classList.add("hidden");
    $("btn-trash-cancel").classList.add("hidden");
  });
  $("btn-trash-confirm").addEventListener("click", () => withBusy($("btn-trash-confirm"), "Trashing…", async () => {
    if (!inspectedApp) return;
    const selected = [];
    document.querySelectorAll(".insp-check:checked").forEach((cb) => selected.push(cb.dataset.path));
    try {
      const res = await api("/api/storage/uninstall", {
        method: "POST",
        body: JSON.stringify({ app_path: inspectedApp.app.path, selected_paths: selected }),
      });
      showBanner(`Moved ${(res.trashed || []).length} item(s) to Trash (${fmtBytes(res.reclaimed_bytes)})`, "ok");
      closeInspector();
      await loadStorage(true);
    } catch (err) {
      showBanner(`Trash failed: ${err.message}`, "err");
    }
  }));

  $("cfg-threshold").addEventListener("input", (e) => {
    $("cfg-threshold-val").textContent = Number(e.target.value).toFixed(2);
  });

  $("settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await withBusy($("btn-save"), "Saving…", async () => {
      const parseRule = (id) => $(id).value.split(",").map((s) => s.trim()).filter(Boolean);
      const payload = {
        allow_auto_create_subfolders: $("cfg-auto-mkdir").checked,
        confidence_threshold: Number($("cfg-threshold").value),
        debounce_sec: Number($("cfg-debounce").value),
        min_age_sec: Number($("cfg-min-age").value),
        stability_checks: Number($("cfg-checks").value),
        stability_interval_sec: Number($("cfg-interval").value),
        kerjaan_dir: $("cfg-kerjaan").value.trim(),
        screenshots_dir: $("cfg-screenshots").value.trim(),
        kuliah_dir: $("cfg-kuliah").value.trim(),
        installers_dir: $("cfg-installers").value.trim(),
        drive_sync_enabled: $("cfg-drive-enabled").checked,
        rclone_remote: $("cfg-remote").value.trim(),
        rules: {
          absensi: parseRule("rule-absensi"),
          kerjaan: parseRule("rule-kerjaan"),
          ai_declarations: parseRule("rule-ai_declarations"),
          kuliah_forensic: parseRule("rule-kuliah_forensic"),
          kuliah: parseRule("rule-kuliah"),
        },
      };
      try {
        await api("/api/settings", { method: "PUT", body: JSON.stringify(payload) });
        showBanner("Saved", "ok");
        await loadDashboard();
      } catch (err) {
        showBanner(`Save failed: ${err.message}`, "err");
      }
    });
  });

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.addEventListener("keydown", (e) => {
    const tag = (e.target && e.target.tagName) || "";
    if (["INPUT", "SELECT", "TEXTAREA"].includes(tag)) {
      if (e.key === "Escape") $("new-folder-bar").classList.add("hidden");
      return;
    }
    if (e.key === "1") switchTab("dashboard");
    else if (e.key === "2") switchTab("activity");
    else if (e.key === "3") switchTab("storage");
    else if (e.key === "4") switchTab("settings");
    else if (e.key === "Escape") {
      $("new-folder-bar").classList.add("hidden");
      closeInspector();
    }
  });

  loadDashboard();
})();
