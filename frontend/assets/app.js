/* =========================================================
   Clipss Pro — gerçek iş arayüzü
   FastAPI /api/jobs ile konuşur; hiçbir veri simüle edilmez.
   ========================================================= */
(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  const STORAGE_KEY = "clipss.pro.job";
  const STAGE_ORDER = ["download", "probe", "audio", "transcribe", "highlights", "translate", "render", "package"];
  const STAGE_LABEL = {
    queued: "Sırada",
    download: "İndirme",
    probe: "İnceleme",
    audio: "Ses çıkarma",
    transcribe: "Transkript",
    highlights: "An seçimi",
    translate: "Çeviri",
    render: "Render",
    package: "Paketleme",
    done: "Tamamlandı",
    failed: "Hata",
    cancelled: "İptal",
    interrupted: "Kesildi",
  };
  const PLACEHOLDERS = {
    youtube: "https://www.youtube.com/watch?v=…",
    instagram: "https://www.instagram.com/reel/…",
    tiktok: "https://www.tiktok.com/@kullanici/video/…",
    x: "https://x.com/kullanici/status/…",
    facebook: "https://www.facebook.com/watch?v=…",
    linkedin: "https://www.linkedin.com/posts/…",
    threads: "https://www.threads.net/@kullanici/post/…",
  };
  const POST_META = { x: "X · GÖNDERİ", linkedin: "LINKEDIN · GÖNDERİ", newsletter: "BÜLTEN · TASLAK" };

  const state = {
    mode: "link",
    platform: null,
    jobId: null,
    job: null,
    result: null,
    clips: [],
    activeClip: 0,
    activePost: "x",
    polling: null,
    startedAt: 0,
    options: {
      clip_count: 12,
      min_duration: 15,
      max_duration: 45,
      aspect: "9:16",
      subtitle_style: "pop",
      brand: "northside",
      layout: "blur",
      language: "auto",
      subtitle_language: "source",
    },
    health: null,
    busy: false,
  };

  const el = {
    form: $("#jobForm"),
    url: $("#url"),
    file: $("#file"),
    drop: $("#drop"),
    dropTitle: $("#dropTitle"),
    dropSub: $("#dropSub"),
    fileMeta: $("#fileMeta"),
    formError: $("#formError"),
    submitLink: $("#submitLink"),
    submitFile: $("#submitFile"),
    clipCount: $("#clipCount"),
    clipCountOut: $("#clipCountOut"),
    minDur: $("#minDur"),
    maxDur: $("#maxDur"),
    language: $("#language"),
    subtitleLanguage: $("#subtitle_language"),
    optBody: $("#optBody"),
    optToggle: $("#optToggle"),
    enginePill: $("#enginePill"),
    enginePillText: $("#enginePillText"),
    engineState: $("#engineState"),
    engineCaps: $("#engineCaps"),
    pipeWhisper: $("#pipeWhisper"),
    footerNote: $("#footerNote"),
    costEstimate: $("#costEstimate"),
    costPower: $("#costPower"),
    job: $("#job"),
    jobId: $("#jobId"),
    jobTitle: $("#jobTitle"),
    jobMessage: $("#jobMessage"),
    jobEta: $("#jobEta"),
    jobBar: $("#jobBar"),
    jobBarFill: $("#jobBarFill"),
    jobPct: $("#jobPct"),
    jobStageLabel: $("#jobStageLabel"),
    jobClock: $("#jobClock"),
    jobStages: $("#jobStages"),
    jobLog: $("#jobLog"),
    cancelJob: $("#cancelJob"),
    results: $("#sonuc"),
    resultTitle: $("#resultTitle"),
    resultSummary: $("#resultSummary"),
    resultMeta: $("#resultMeta"),
    downloadZip: $("#downloadZip"),
    downloadTranscript: $("#downloadTranscript"),
    downloadSub: $("#downloadSub"),
    downloadTitle: $("#downloadTitle"),
    clips: $("#clips"),
    social: $("#social"),
    socialFor: $("#socialFor"),
    socialText: $("#socialText"),
    socialMeta: $("#socialMeta"),
    copyPost: $("#copyPost"),
    toast: $("#toast"),
  };

  /* ---------------------------------------------------------------- utils */
  const fmtTime = (seconds) => {
    const value = Math.max(0, Math.round(Number(seconds) || 0));
    const m = Math.floor(value / 60);
    const s = value % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  };

  const fmtDuration = (seconds) => {
    const value = Math.max(0, Number(seconds) || 0);
    if (value < 60) return `${value.toFixed(1)} sn`;
    const m = Math.floor(value / 60);
    const s = Math.round(value % 60);
    return `${m} dk ${String(s).padStart(2, "0")} sn`;
  };

  const fmtEta = (seconds) => {
    if (seconds == null) return "—";
    const value = Number(seconds) || 0;
    if (value <= 5) return "bitiyor…";
    if (value < 60) return `~${Math.round(value)} sn kaldı`;
    return `~${Math.ceil(value / 60)} dk kaldı`;
  };

  let toastTimer = null;
  const toast = (message) => {
    el.toast.textContent = message;
    el.toast.classList.add("is-visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.toast.classList.remove("is-visible"), 2400);
  };

  const setError = (message) => {
    if (!message) {
      el.formError.hidden = true;
      el.formError.textContent = "";
      return;
    }
    el.formError.hidden = false;
    el.formError.textContent = message;
  };

  const api = async (path, options = {}) => {
    const response = await fetch(path, options);
    const type = response.headers.get("content-type") || "";
    const payload = type.includes("application/json") ? await response.json() : await response.text();
    if (!response.ok) {
      const detail = typeof payload === "object" && payload ? payload.detail : payload;
      throw new Error(detail || `İstek başarısız (${response.status})`);
    }
    return payload;
  };

  /* --------------------------------------------------------------- health */
  async function loadHealth() {
    try {
      const health = await api("/api/health");
      state.health = health;
      const caps = health.capabilities || {};
      const ok = Boolean(caps.ffmpeg && caps.ffprobe && caps.whisper);
      const partial = Boolean(caps.ffmpeg && caps.ffprobe);

      el.enginePill.dataset.state = ok ? "ready" : partial ? "degraded" : "down";
      el.enginePillText.textContent = ok
        ? `Motor hazır · ${caps.whisper_model || "whisper"}`
        : partial
          ? "Whisper eksik"
          : "FFmpeg bulunamadı";
      el.engineState.dataset.state = ok ? "ready" : "degraded";
      el.engineState.textContent = ok ? "hazır" : partial ? "eksik" : "kapalı";
      el.pipeWhisper.textContent = caps.whisper
        ? `faster-whisper · ${caps.whisper_model || "small"} · ${caps.device || "cpu"}`
        : "faster-whisper kurulu değil";
      el.footerNote.textContent = ok
        ? `Motor hazır · ${caps.device || "cpu"}/${caps.compute_type || "int8"} · max ${caps.max_clips} klip`
        : "Motor eksik: README'deki kurulum adımlarını çalıştır.";

      $$(".cap-chip", el.engineCaps).forEach((chip) => {
        const key = chip.dataset.cap;
        chip.dataset.ok = caps[key] ? "1" : "0";
        if (key === "llm") chip.textContent = caps.llm_rerank ? "LLM sıralama" : "LLM kapalı";
      });

      if (caps.default_clips) {
        state.options.clip_count = Math.min(state.options.clip_count, caps.max_clips || 15);
        el.clipCount.max = String(caps.max_clips || 15);
        el.clipCount.value = String(state.options.clip_count);
        el.clipCountOut.textContent = String(state.options.clip_count);
        updateSliderFill();
      }
      if (caps.max_duration_seconds) {
        el.costEstimate.textContent = "~0,5–1,5× video süresi";
      }
    } catch (error) {
      el.enginePill.dataset.state = "down";
      el.enginePillText.textContent = "API'ye ulaşılamıyor";
      el.engineState.dataset.state = "degraded";
      el.engineState.textContent = "kapalı";
      el.footerNote.textContent = "API'ye ulaşılamıyor. Sunucu çalışıyor mu?";
      console.warn("health failed", error);
    }
  }

  /* ------------------------------------------------------------ form bits */
  function setMode(mode) {
    state.mode = mode;
    $$(".tab").forEach((tab) => {
      const active = tab.dataset.mode === mode;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
    });
    $("#pane-link").hidden = mode !== "link";
    $("#pane-file").hidden = mode !== "file";
    setError("");
    if (mode === "link") el.url?.focus({ preventScroll: true });
  }

  function setPlatform(id) {
    state.platform = id;
    $$(".plat").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.platform === id));
    });
    if (id && PLACEHOLDERS[id]) el.url.placeholder = PLACEHOLDERS[id];
    else el.url.placeholder = "Video bağlantısını buraya yapıştır…";
  }

  function parseOptions() {
    const clipCount = Math.max(1, Math.min(Number(el.clipCount.value) || 12, Number(el.clipCount.max) || 15));
    let minDur = Math.max(8, Math.min(Number(el.minDur.value) || 15, 90));
    let maxDur = Math.max(20, Math.min(Number(el.maxDur.value) || 45, 120));
    if (maxDur < minDur + 5) maxDur = minDur + 5;
    el.minDur.value = String(minDur);
    el.maxDur.value = String(maxDur);
    return {
      ...state.options,
      clip_count: clipCount,
      min_duration: minDur,
      max_duration: maxDur,
      language: el.language.value || "auto",
      subtitle_language: el.subtitleLanguage?.value || "source",
    };
  }

  function updateSliderFill() {
    const input = el.clipCount;
    const min = Number(input.min) || 1;
    const max = Number(input.max) || 15;
    const pct = ((Number(input.value) - min) / Math.max(1, max - min)) * 100;
    input.style.setProperty("--fill", `${pct}%`);
  }

  // Rough local estimate: Whisper (small) + x264 on CPU runs near real time.
  // Shown before the job so the price is visible before spending anything.
  function estimateForFile(file) {
    if (!el.costEstimate) return;
    const video = document.createElement("video");
    video.preload = "metadata";
    video.muted = true;
    const url = URL.createObjectURL(file);
    const cleanup = () => URL.revokeObjectURL(url);
    video.addEventListener("loadedmetadata", () => {
      const seconds = Number(video.duration);
      if (!Number.isFinite(seconds) || seconds <= 0) {
        cleanup();
        return;
      }
      const processingSeconds = Math.max(20, seconds * 1.05);
      const minutes = Math.max(1, Math.round(processingSeconds / 60));
      const usd = (processingSeconds / 3600) * 0.24;
      el.costEstimate.textContent = `~${minutes} dk · ${formatCost(usd)}`;
      if (el.costPower) {
        const kwh = (processingSeconds / 3600) * 0.12;
        el.costPower.textContent = `~${(kwh * 2.6).toFixed(2)} ₺`;
      }
      cleanup();
    }, { once: true });
    video.addEventListener("error", cleanup, { once: true });
    video.src = url;
  }

  function setSeg(group, value) {
    const container = $(`.seg[data-group="${group}"]`);
    if (!container) return;
    $$("button", container).forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.value === value));
    });
    state.options[group] = value;
    if (group === "aspect") document.documentElement.dataset.frame = value;
    if (group === "subtitle_style") document.documentElement.dataset.caption = value;
    if (group === "brand") document.documentElement.dataset.brand = value;
  }

  /* --------------------------------------------------------------- submit */
  function setBusy(busy) {
    state.busy = busy;
    [el.submitLink, el.submitFile].forEach((button) => {
      if (!button) return;
      button.disabled = busy;
      button.setAttribute("aria-disabled", String(busy));
    });
    el.submitLink.textContent = "";
    el.submitLink.insertAdjacentHTML(
      "beforeend",
      busy ? "İş başlatılıyor…" : 'Klipleri çıkar <svg class="ic"><use href="#i-arrow"/></svg>'
    );
  }

  async function submitJob(event) {
    event.preventDefault();
    if (state.busy) return;
    setError("");

    const form = new FormData();
    form.append("options", JSON.stringify(parseOptions()));

    if (state.mode === "file") {
      const file = el.file.files?.[0];
      if (!file) {
        setError("Önce bir video dosyası seç.");
        el.drop?.focus();
        return;
      }
      form.append("file", file, file.name);
    } else {
      const url = el.url.value.trim();
      if (!url) {
        setError("Bir video bağlantısı yapıştır ya da dosya yükle.");
        el.url.focus();
        return;
      }
      try {
        const parsed = new URL(url);
        if (!/^https?:$/.test(parsed.protocol)) throw new Error();
      } catch {
        setError("Geçerli bir http(s) bağlantısı gir.");
        el.url.focus();
        return;
      }
      form.append("url", url);
    }

    setBusy(true);
    try {
      const job = await api("/api/jobs", { method: "POST", body: form });
      beginJob(job);
    } catch (error) {
      setError(error.message || "İş başlatılamadı.");
    } finally {
      setBusy(false);
    }
  }

  /* ------------------------------------------------------------- job flow */
  function resetJobUI() {
    el.results.hidden = true;
    el.clips.innerHTML = "";
    el.jobLog.innerHTML = "";
    $$(".job-stages li", el.jobStages).forEach((li) => (li.dataset.state = ""));
    $$("#pipe li").forEach((li) => (li.dataset.state = ""));
  }

  function beginJob(job) {
    state.jobId = job.id;
    state.job = job;
    state.result = null;
    state.clips = [];
    state.startedAt = Date.now();
    localStorage.setItem(STORAGE_KEY, job.id);

    resetJobUI();
    el.job.hidden = false;
    el.jobId.textContent = job.id;
    el.jobTitle.textContent = "Analiz sürüyor…";
    updateJob(job);
    el.job.scrollIntoView({ behavior: "smooth", block: "start" });

    if (state.polling) clearInterval(state.polling);
    state.polling = setInterval(async () => {
      try {
        const current = await api(`/api/jobs/${state.jobId}`);
        updateJob(current);
        if (["completed", "failed", "cancelled"].includes(current.status)) {
          clearInterval(state.polling);
          state.polling = null;
          if (current.status === "completed") showResults(current);
        }
      } catch (error) {
        clearInterval(state.polling);
        state.polling = null;
        el.jobTitle.textContent = "Bağlantı koptu";
        el.jobMessage.textContent = error.message || "İş durumu alınamadı.";
      }
    }, 1300);
  }

  function stageIndex(stage) {
    const index = STAGE_ORDER.indexOf(stage);
    return index === -1 ? -1 : index;
  }

  function updateJob(job) {
    state.job = job;
    const progress = Math.max(0, Math.min(100, Number(job.progress) || 0));
    const stage = job.stage || "queued";
    const status = job.status;

    el.jobBar.setAttribute("aria-valuenow", String(progress));
    el.jobBarFill.style.width = `${progress}%`;
    el.jobPct.textContent = `${Math.round(progress)}%`;
    el.jobStageLabel.textContent = STAGE_LABEL[stage] || stage;
    el.jobMessage.textContent = job.message || "Çalışıyor…";
    el.jobEta.textContent = status === "running" ? fmtEta(job.eta_seconds) : status === "queued" ? "sırada" : "";

    const elapsed = job.metrics?.started_ts
      ? Math.max(0, Date.now() / 1000 - Number(job.metrics.started_ts))
      : (Date.now() - state.startedAt) / 1000;
    el.jobClock.textContent = fmtTime(elapsed);

    if (status === "completed") {
      el.jobTitle.textContent = "Klipler hazır.";
      el.jobEta.textContent = "";
    } else if (status === "failed") {
      el.jobTitle.textContent = "İş başarısız.";
      el.jobEta.textContent = "";
      setError(job.error || job.message || "Bilinmeyen hata.");
    } else if (status === "cancelled") {
      el.jobTitle.textContent = "İş iptal edildi.";
      el.jobEta.textContent = "";
    } else if (status === "queued") {
      el.jobTitle.textContent = "Sıraya alındı.";
    }

    const currentIndex = stageIndex(stage);
    $$(".job-stages li", el.jobStages).forEach((li, index) => {
      let value = "";
      if (status === "completed") value = "done";
      else if (status === "failed" && (currentIndex === -1 || index === currentIndex)) value = "failed";
      else if (currentIndex > index) value = "done";
      else if (currentIndex === index) value = "running";
      li.dataset.state = value;
    });

    let pipeStage = stage;
    if (stage === "probe" || stage === "audio") pipeStage = "download";
    if (stage === "translate") pipeStage = "highlights";
    if (stage === "done") pipeStage = "package";
    const pipeIndex = stageIndex(pipeStage);
    $$("#pipe li").forEach((li, index) => {
      let value = "";
      if (status === "completed") value = "done";
      else if (pipeIndex > index) value = "done";
      else if (pipeIndex === index) value = "running";
      li.dataset.state = value;
      const label = $(".pipe-state", li);
      if (label) label.textContent = value === "done" ? "tamam" : value === "running" ? "çalışıyor" : "bekliyor";
    });

    renderLogs(job.logs || []);
  }

  function renderLogs(logs) {
    if (!logs.length) {
      el.jobLog.textContent = "Günlük bekleniyor…";
      return;
    }
    const nearBottom = el.jobLog.scrollHeight - el.jobLog.scrollTop - el.jobLog.clientHeight < 40;
    el.jobLog.innerHTML = logs
      .map((entry) => {
        const time = (entry.at || "").split("T")[1]?.slice(0, 8) || "";
        const level = entry.level === "warning" ? "lg-warning" : entry.level === "error" ? "lg-error" : "";
        const message = String(entry.message || "").replace(/[<>&]/g, (c) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;" }[c]));
        return `<span class="lg-time">${time}</span> <span class="${level}">${message}</span>`;
      })
      .join("\n");
    if (nearBottom) el.jobLog.scrollTop = el.jobLog.scrollHeight;
  }

  async function cancelJob() {
    if (!state.jobId) return;
    el.cancelJob.disabled = true;
    try {
      const job = await api(`/api/jobs/${state.jobId}/cancel`, { method: "POST" });
      updateJob(job);
      toast("İptal isteği gönderildi.");
    } catch (error) {
      toast(error.message || "İptal edilemedi.");
    } finally {
      el.cancelJob.disabled = false;
    }
  }

  /* -------------------------------------------------------------- results */
  function showResults(job) {
    const result = job.result;
    if (!result || !result.clips?.length) return;
    state.result = result;
    state.clips = result.clips;
    state.activeClip = 0;
    state.activePost = "x";

    document.documentElement.dataset.frame = result.options?.aspect || state.options.aspect;
    setSeg("aspect", result.options?.aspect || state.options.aspect);
    setSeg("subtitle_style", result.options?.subtitle_style || state.options.subtitle_style);
    setSeg("brand", result.options?.brand || state.options.brand);

    const captionLang = (result.subtitle_language || result.language || "").toUpperCase();
    const translated = captionLang && captionLang !== (result.language || "").toUpperCase();
    el.resultSummary.textContent = `${result.clip_count} klip · ${fmtDuration(result.duration)} kaynak · konuşma dili ${result.language}${translated ? ` · altyazı ${captionLang}` : ""} · işlem ${fmtDuration(result.cost?.processing_seconds || 0)}.`;
    const captionsOff = result.options?.subtitle_style === "none";
    if (el.downloadTitle) el.downloadTitle.textContent = captionsOff ? "Tüm klipler" : "Tüm klipler + altyazılar";
    el.downloadSub.textContent = captionsOff
      ? `${result.clip_count} MP4, transkript ve sosyal metinler tek ZIP'te.`
      : `${result.clip_count} MP4, ${result.clip_count} SRT, transkript ve sosyal metinler tek ZIP'te.`;
    el.downloadZip.href = result.download_url;
    el.downloadTranscript.href = result.transcript_url;

    const cost = result.cost || {};
    const alignedCount = (result.clips || []).filter(
      (clip) => clip.aligned?.start && clip.aligned?.end
    ).length;
    const meta = [
      `${result.language.toUpperCase()}${translated ? ` → ${captionLang}` : ""} · %${Math.round((result.language_probability || 0) * 100)} güven`,
      `${result.clip_count} klip`,
      alignedCount ? `${alignedCount}/${result.clip_count} tam cümle` : null,
      `işlem ${fmtDuration(cost.processing_seconds || 0)}`,
      `maliyet ${formatCost(cost.total_usd)}`,
      result.selection?.mode === "llm+heuristic" ? "LLM + sezgisel" : "sezgisel seçim",
      ...(captionsOff ? ["altyazı kapalı"] : []),
    ].filter(Boolean);
    el.resultMeta.innerHTML = meta.map((text) => `<span>${text}</span>`).join("");

    renderClips();
    renderSocial();
    el.results.hidden = false;
    el.results.scrollIntoView({ behavior: "smooth", block: "start" });
    toast(`${result.clip_count} klip hazır.`);
  }

  function formatCost(usd) {
    const value = Number(usd) || 0;
    if (value <= 0) return "0 ₺";
    return `$${value.toFixed(4)}`;
  }

  function renderClips() {
    el.clips.innerHTML = state.clips
      .map((clip, index) => {
        const score = clip.score || {};
        const bars = [
          ["Kanca", score.hook],
          ["Akış", score.flow],
          ["Değer", score.value],
          ["Trend", score.trend],
        ]
          .map(
            ([label, value]) => `
              <div><em>${label}</em><i><b style="--w:${Math.max(0, Math.min(100, Number(value) || 0))}%"></b></i></div>`
          )
          .join("");
        return `
          <article class="clip${index === 0 ? " is-active" : ""}" data-index="${index}">
            <div class="clip-media">
              <video src="${clip.video_url}"${clip.thumb_url ? ` poster="${clip.thumb_url}"` : ""} controls preload="metadata" playsinline></video>
            </div>
            <div class="clip-body">
              <div class="clip-top">
                <span class="badge-score">${score.overall ?? "–"}<small>VİRAL</small></span>
                <span class="badge-dur">${fmtDuration(clip.duration)}</span>
              </div>
              <h3>${escapeHtml(clip.title)}</h3>
              <p>${escapeHtml(clip.reason || "")}</p>
              <div class="clip-score">
                <div class="clip-score-top"><strong>${score.overall ?? "–"}<span>/100</span></strong><span class="clip-time">${fmtTime(clip.start)} → ${fmtTime(clip.end)}</span></div>
                <div class="clip-score-bars">${bars}</div>
              </div>
              <p class="clip-transcript">${escapeHtml(clip.transcript || "")}</p>
              <div class="clip-actions">
                <a href="${clip.video_url}" download="${clip.filename}"><svg class="ic"><use href="#i-download"/></svg> MP4</a>
                ${clip.subtitle_url ? `<a href="${clip.subtitle_url}" download><svg class="ic"><use href="#i-download"/></svg> SRT</a>` : ""}
                <button class="clip-social-btn" type="button" data-social="${index}">Sosyal metin</button>
              </div>
            </div>
          </article>`;
      })
      .join("");

    $$("[data-social]", el.clips).forEach((button) => {
      button.addEventListener("click", () => selectClip(Number(button.dataset.social), true));
    });
    $$(".clip", el.clips).forEach((card) => {
      card.addEventListener("click", (event) => {
        if (event.target.closest("video, a, button")) return;
        selectClip(Number(card.dataset.index), false);
      });
    });
  }

  function selectClip(index, scroll) {
    state.activeClip = index;
    $$(".clip", el.clips).forEach((card) => {
      card.classList.toggle("is-active", Number(card.dataset.index) === index);
    });
    renderSocial();
    if (scroll) el.social.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function renderSocial() {
    const clip = state.clips[state.activeClip];
    if (!clip) return;
    const post = clip.social?.[state.activePost] || "";
    el.socialFor.textContent = `Klip ${String(clip.index).padStart(2, "0")} · ${clip.title}`;
    el.socialText.textContent = post;
    el.socialMeta.textContent = POST_META[state.activePost] || "METİN";
    $$(".social-tabs button").forEach((button) => {
      const active = button.dataset.post === state.activePost;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-selected", String(active));
    });
  }

  async function copyPost() {
    const text = el.socialText.textContent || "";
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      toast("Gönderi kopyalandı.");
    } catch {
      const area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      try {
        document.execCommand("copy");
        toast("Gönderi kopyalandı.");
      } catch {
        toast("Kopyalanamadı.");
      }
      area.remove();
    }
  }

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  /* ------------------------------------------------------------- wiring up */
  $$(".tab").forEach((tab) => {
    tab.addEventListener("click", () => setMode(tab.dataset.mode));
    tab.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
      event.preventDefault();
      const next = state.mode === "link" ? "file" : "link";
      setMode(next);
      $(`.tab[data-mode="${next}"]`)?.focus();
    });
  });

  $$(".plat").forEach((button) => {
    button.addEventListener("click", () => {
      if (state.mode !== "link") setMode("link");
      const id = button.dataset.platform;
      setPlatform(state.platform === id ? null : id);
      if (state.platform) el.url.focus({ preventScroll: true });
    });
  });

  el.url?.addEventListener("input", () => {
    const value = el.url.value.trim().toLowerCase();
    if (!value) return;
    const match = Object.entries(PLACEHOLDERS).find(([key]) => value.includes(`${key}.com`) || (key === "x" && value.includes("x.com")));
    setPlatform(match ? match[0] : null);
  });

  el.file?.addEventListener("change", () => {
    const file = el.file.files?.[0];
    if (!file) return;
    el.dropTitle.textContent = file.name;
    el.dropSub.textContent = `${(file.size / 1024 / 1024).toFixed(1)} MB · değiştirmek için tıkla`;
    el.fileMeta.textContent = `${file.name} · ${(file.size / 1024 / 1024).toFixed(1)} MB · bu makinede işlenecek`;
    estimateForFile(file);
    setError("");
  });

  el.drop?.addEventListener("click", () => el.file.click());
  el.drop?.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      el.file.click();
    }
  });
  ["dragenter", "dragover"].forEach((name) => {
    el.drop?.addEventListener(name, (event) => {
      event.preventDefault();
      el.drop.classList.add("is-drag");
    });
  });
  ["dragleave", "drop"].forEach((name) => {
    el.drop?.addEventListener(name, (event) => {
      event.preventDefault();
      el.drop.classList.remove("is-drag");
    });
  });
  el.drop?.addEventListener("drop", (event) => {
    const file = event.dataTransfer?.files?.[0];
    if (!file) return;
    const transfer = new DataTransfer();
    transfer.items.add(file);
    el.file.files = transfer.files;
    el.file.dispatchEvent(new Event("change"));
  });

  el.clipCount?.addEventListener("input", () => {
    el.clipCountOut.textContent = el.clipCount.value;
    state.options.clip_count = Number(el.clipCount.value);
    updateSliderFill();
  });
  el.minDur?.addEventListener("change", () => {
    const min = Number(el.minDur.value) || 15;
    if (Number(el.maxDur.value) < min + 5) el.maxDur.value = String(Math.min(120, min + 5));
  });

  $$(".seg").forEach((group) => {
    const name = group.dataset.group;
    $$("button", group).forEach((button) => {
      button.addEventListener("click", () => setSeg(name, button.dataset.value));
    });
  });

  el.optToggle?.addEventListener("click", () => {
    const open = el.optBody.hidden;
    el.optBody.hidden = !open;
    el.optToggle.setAttribute("aria-expanded", String(open));
    el.optToggle.textContent = open ? "Gizle" : "Gelişmiş";
  });

  el.form?.addEventListener("submit", submitJob);
  el.cancelJob?.addEventListener("click", cancelJob);
  el.copyPost?.addEventListener("click", copyPost);
  $$(".social-tabs button").forEach((button) => {
    button.addEventListener("click", () => {
      state.activePost = button.dataset.post;
      renderSocial();
    });
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") setError("");
  });

  /* --------------------------------------------------------------- resume */
  async function resume() {
    const jobId = localStorage.getItem(STORAGE_KEY);
    if (!jobId) return;
    try {
      const job = await api(`/api/jobs/${jobId}`);
      if (job.status === "completed" && job.result) {
        el.job.hidden = false;
        el.jobId.textContent = job.id;
        state.jobId = job.id;
        state.job = job;
        updateJob(job);
        showResults(job);
      } else if (["queued", "running"].includes(job.status)) {
        beginJob(job);
      } else {
        localStorage.removeItem(STORAGE_KEY);
      }
    } catch {
      localStorage.removeItem(STORAGE_KEY);
    }
  }

  updateSliderFill();
  loadHealth().then(resume);
})();
