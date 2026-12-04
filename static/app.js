/* Helios Compass Client Controller — Zero innerHTML DOM construction */

const state = {
  items: [],
  selectedId: null,
  tab: "all",
  scope: "all",
  soloOnly: false,
  certOnly: false,
  excludeExams: true,
  skill: "",
  query: "",
  beacons: [],
  orbitAngle: 0,
  reducedMotion: window.matchMedia("(prefers-reduced-motion: reduce)").matches,
};

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function clearNode(node) {
  while (node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

function scopeLabel(scope) {
  const map = {
    district_college: "College / District",
    maharashtra: "Maharashtra State",
    india_national: "India National",
    global: "Global",
  };
  return map[scope] || scope;
}

function initThemeSwitcher() {
  const saved = localStorage.getItem("helios-theme") || "luminary";
  document.documentElement.setAttribute("data-theme", saved);
  document.querySelectorAll(".theme-btn").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.themeTarget === saved);
    btn.addEventListener("click", () => {
      const target = btn.dataset.themeTarget || "luminary";
      document.documentElement.setAttribute("data-theme", target);
      localStorage.setItem("helios-theme", target);
      document.querySelectorAll(".theme-btn").forEach((b) => {
        b.classList.toggle("is-active", b === btn);
      });
      drawRadarFrame();
    });
  });
}

function updateIstClock() {
  const clockEl = document.getElementById("ist-clock-value");
  if (!clockEl) return;
  const fmt = new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: true,
  });
  clockEl.textContent = `${fmt.format(new Date())} IST`;
}

async function fetchHackathons() {
  const params = new URLSearchParams({
    tab: state.tab,
    scope: state.scope,
    solo_only: String(state.soloOnly),
    cert_only: String(state.certOnly),
    exclude_exam_clashes: String(state.excludeExams),
    skill: state.skill,
    q: state.query,
  });
  const resp = await fetch(`/api/hackathons?${params.toString()}`);
  const data = await resp.json();
  state.items = data.items || [];

  document.getElementById("stat-active").textContent = String(data.counts.all || 0);
  document.getElementById("stat-closing").textContent = String(data.counts.closing_soon || 0);
  document.getElementById("stat-maharashtra").textContent = String(data.counts.maharashtra_total || 0);
  document.getElementById("count-all").textContent = String(data.counts.all || 0);
  document.getElementById("count-closing").textContent = String(data.counts.closing_soon || 0);
  document.getElementById("count-live").textContent = String(data.counts.live_now || 0);
  document.getElementById("count-upcoming").textContent = String(data.counts.upcoming || 0);

  const scanNote = document.getElementById("scan-status-note");
  if (data.latest_scan) {
    scanNote.textContent = `${data.latest_scan.verified_count} verified · ${data.latest_scan.filtered_out_count} filtered out · ${data.latest_scan.notes}`;
  }

  renderHackathonList();
  if (state.items.length > 0) {
    const stillExists = state.items.find((x) => x.id === state.selectedId);
    selectHackathon(stillExists ? stillExists.id : state.items[0].id);
  } else {
    document.getElementById("inspector-empty").classList.remove("is-hidden");
    document.getElementById("inspector-content").classList.add("is-hidden");
  }
}

function renderHackathonList() {
  const container = document.getElementById("hackathon-list");
  clearNode(container);

  if (state.items.length === 0) {
    container.appendChild(el("p", "meta-note", "No active free hackathons match your current filters."));
    return;
  }

  state.items.forEach((h) => {
    const row = el("article", `hack-row${h.id === state.selectedId ? " is-selected" : ""}`);
    row.setAttribute("tabindex", "0");

    const top = el("div", "hack-row-top");
    const clashSuffix = h.exam_clash ? ` · Exam Clash: ${h.exam_clash_title}` : "";
    top.appendChild(el("span", "hack-scope-line", `${scopeLabel(h.scope)} · ${h.source} · ${h.region}${clashSuffix}`));
    top.appendChild(el("span", "hack-countdown tabular", h.countdown_label));
    row.appendChild(top);

    row.appendChild(el("h3", "hack-title", h.title));

    const metrics = el("div", "hack-metrics tabular");
    metrics.appendChild(el("span", "", `AI Fit ${h.ai_fit_score}/100`));
    metrics.appendChild(el("span", "", `Blue Ocean ${h.blue_ocean_score}/100 (${h.competition_tier})`));
    metrics.appendChild(el("span", "", h.rule_card.solo_ok ? "Solo OK" : `Team ${h.rule_card.team_min}-${h.rule_card.team_max}`));
    metrics.appendChild(el("span", "", h.rule_card.certificate_verified ? "Cert Verified" : "Cert Unconfirmed"));
    metrics.appendChild(el("span", "", `Closes ${h.reg_closes_display}`));
    row.appendChild(metrics);

    row.appendChild(el("div", "hack-skills-line", `Skills: ${h.ai_skills.slice(0, 4).join(" · ")}`));

    row.addEventListener("click", () => selectHackathon(h.id));
    row.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        selectHackathon(h.id);
      }
    });
    container.appendChild(row);
  });
}

function selectHackathon(id) {
  state.selectedId = id;
  const h = state.items.find((x) => x.id === id);
  if (!h) return;

  renderHackathonList();
  document.getElementById("inspector-empty").classList.add("is-hidden");
  document.getElementById("inspector-content").classList.remove("is-hidden");

  document.getElementById("insp-verdict").textContent = h.rule_card.verdict_5sec;
  document.getElementById("insp-scores").textContent = `AI Fit ${h.ai_fit_score}/100 · Blue Ocean ${h.blue_ocean_score}/100`;
  document.getElementById("insp-title").textContent = h.title;
  document.getElementById("insp-meta").textContent = `${h.organizer} · ${h.region} · Build: ${h.build_window_display}`;

  const officialLink = document.getElementById("insp-official-link");
  officialLink.href = h.official_url;
  document.getElementById("insp-ics-link").href = `/api/hackathons/${h.id}/calendar.ics`;
  document.getElementById("insp-gcal-link").href = h.google_calendar_url;

  const ruleGrid = document.getElementById("insp-rule-grid");
  clearNode(ruleGrid);
  const rules = [
    ["Registration Fee", `INR ${h.rule_card.fee_inr} (100% Free)`],
    ["Team Size", h.rule_card.solo_ok ? `Solo OK (1-${h.rule_card.team_max})` : `Team ${h.rule_card.team_min}-${h.rule_card.team_max}`],
    ["Certificate", h.rule_card.certificate_verified ? `Verified (${h.rule_card.certificate_evidence})` : "Unconfirmed"],
    ["Paid API Keys", h.rule_card.paid_api_required ? "Optional" : "Zero Required"],
    ["Deliverables", h.rule_card.deliverables.join(", ")],
    ["Portfolio Value", h.portfolio_value_note],
  ];
  rules.forEach(([dtText, ddText]) => {
    const wrap = el("div", "rule-item");
    wrap.appendChild(el("dt", "", dtText));
    wrap.appendChild(el("dd", "", ddText));
    ruleGrid.appendChild(wrap);
  });

  const ideasBox = document.getElementById("insp-ideas");
  clearNode(ideasBox);
  h.blue_ocean_analysis.ideas.forEach((idea) => {
    const card = el("div", "idea-card");
    card.appendChild(el("h5", "", idea.title));
    card.appendChild(el("p", "", `Rejected Cliché: ${idea.rejected_cliche}`));
    card.appendChild(el("p", "", `Live Pipeline: ${idea.live_pipeline_spec}`));
    card.appendChild(el("p", "", `Key-Free Docker Fallback: ${idea.docker_fallback}`));
    card.appendChild(el("p", "", `Demo Hook: ${idea.demo_walkthrough_hook}`));
    ideasBox.appendChild(card);
  });

  document.getElementById("trk-status").value = h.tracker_status || "saved";
  document.getElementById("trk-github").value = h.github_url || "";
  document.getElementById("trk-live").value = h.live_url || "";
  document.getElementById("trk-pdf").value = h.pdf_url || "";
  document.getElementById("trk-notes").value = h.notes || "";
  document.getElementById("trk-feedback").textContent = "";
  document.getElementById("canvas-selected-label").textContent = `${h.title} (${h.ai_fit_score}/100)`;
}

async function fetchRoadmap() {
  const resp = await fetch("/api/roadmap/summary");
  const data = await resp.json();
  document.getElementById("roadmap-summary-note").textContent =
    `Average AI Fit ${data.avg_ai_fit_score}/100 across ${data.total_active} verified opportunities.`;
  const bars = document.getElementById("roadmap-bars");
  clearNode(bars);
  const maxVal = Math.max(1, ...Object.values(data.skill_coverage || {}));
  Object.entries(data.skill_coverage || {}).forEach(([skill, count]) => {
    const row = el("div", "bar-row");
    const labelLine = el("div", "bar-label-line");
    labelLine.appendChild(el("span", "", skill));
    labelLine.appendChild(el("span", "tabular", `${count} events`));
    const track = el("div", "bar-track");
    const fill = el("div", "bar-fill");
    fill.style.width = `${Math.round((Number(count) / maxVal) * 100)}%`;
    track.appendChild(fill);
    row.appendChild(labelLine);
    row.appendChild(track);
    bars.appendChild(row);
  });
}

async function fetchExams() {
  const resp = await fetch("/api/exams");
  const list = await resp.json();
  const ul = document.getElementById("exam-list");
  clearNode(ul);
  if (!list.length) {
    ul.appendChild(el("li", "meta-note", "No exam blackout dates added."));
    return;
  }
  list.forEach((ex) => {
    const li = el("li", "exam-item");
    li.appendChild(el("span", "", `${ex.title} (${ex.starts_ist.slice(0, 10)} -> ${ex.ends_ist.slice(0, 10)})`));
    const delBtn = el("button", "pill-btn", "Remove");
    delBtn.type = "button";
    delBtn.addEventListener("click", async () => {
      await fetch(`/api/exams/${ex.id}`, { method: "DELETE" });
      await fetchExams();
      await fetchHackathons();
    });
    li.appendChild(delBtn);
    ul.appendChild(li);
  });
}

async function fetchTelegramPreview() {
  const resp = await fetch("/api/telegram/preview");
  const data = await resp.json();
  document.getElementById("telegram-status-note").textContent = data.setup_hint;
  document.getElementById("telegram-console").textContent = data.sample_alert;
}

/* Spatial 3D-Projected Orbital Sextant Canvas */
function drawRadarFrame() {
  const canvas = document.getElementById("radar-canvas");
  if (!canvas) return;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const rect = canvas.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;

  canvas.width = Math.round(rect.width * dpr);
  canvas.height = Math.round(rect.height * dpr);
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.scale(dpr, dpr);

  const styles = getComputedStyle(document.documentElement);
  const bg = styles.getPropertyValue("--canvas-bg").trim() || "#EFEAE1";
  const ringStroke = styles.getPropertyValue("--ring-stroke").trim() || "rgba(21,20,18,0.18)";
  const accent = styles.getPropertyValue("--accent").trim() || "#A56A24";
  const textCol = styles.getPropertyValue("--text").trim() || "#151412";

  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, rect.width, rect.height);

  const cx = rect.width * 0.5;
  const cy = rect.height * 0.52;
  const rx = rect.width * 0.43;
  const ry = rect.height * 0.39;

  // Orbital rings
  [0.36, 0.68, 0.98].forEach((scale) => {
    ctx.beginPath();
    ctx.ellipse(cx, cy, rx * scale, ry * scale, 0, 0, Math.PI * 2);
    ctx.strokeStyle = ringStroke;
    ctx.lineWidth = 1;
    ctx.stroke();
  });

  // Sextant degree ticks along outer horizon
  for (let deg = 0; deg < 360; deg += 15) {
    const rad = (deg * Math.PI) / 180;
    const inner = deg % 45 === 0 ? 0.92 : 0.96;
    ctx.beginPath();
    ctx.moveTo(cx + Math.cos(rad) * rx * inner, cy + Math.sin(rad) * ry * inner);
    ctx.lineTo(cx + Math.cos(rad) * rx * 1.0, cy + Math.sin(rad) * ry * 1.0);
    ctx.strokeStyle = ringStroke;
    ctx.lineWidth = deg % 45 === 0 ? 1.25 : 0.8;
    ctx.stroke();
  }

  // Sextant sweep line
  const sweepAngle = state.orbitAngle * 1.8;
  ctx.beginPath();
  ctx.moveTo(cx, cy);
  ctx.lineTo(cx + Math.cos(sweepAngle) * rx * 0.98, cy + Math.sin(sweepAngle) * ry * 0.98);
  ctx.strokeStyle = accent;
  ctx.globalAlpha = 0.35;
  ctx.lineWidth = 1.5;
  ctx.stroke();
  ctx.globalAlpha = 1;

  // Sextant crosshairs
  ctx.beginPath();
  ctx.moveTo(cx - rx, cy);
  ctx.lineTo(cx + rx, cy);
  ctx.moveTo(cx, cy - ry);
  ctx.lineTo(cx, cy + ry);
  ctx.strokeStyle = ringStroke;
  ctx.stroke();

  const scopeRadiusFactor = {
    district_college: 0.36,
    maharashtra: 0.52,
    india_national: 0.68,
    global: 0.94,
  };

  state.beacons = [];
  state.items.forEach((h, idx) => {
    const factor = scopeRadiusFactor[h.scope] || 0.72;
    const angle = state.orbitAngle + idx * 1.15;
    const x = cx + Math.cos(angle) * rx * factor;
    const y = cy + Math.sin(angle) * ry * factor;
    const isSel = h.id === state.selectedId;
    const radius = isSel ? 7.5 : 5;

    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fillStyle = isSel ? accent : textCol;
    ctx.fill();

    if (isSel) {
      ctx.beginPath();
      ctx.arc(x, y, 13, 0, Math.PI * 2);
      ctx.strokeStyle = accent;
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }
    state.beacons.push({ id: h.id, x, y, title: h.title });
  });
}

function startRadarAnimation() {
  const canvas = document.getElementById("radar-canvas");
  if (!canvas) return;
  const ro = new ResizeObserver(() => drawRadarFrame());
  ro.observe(canvas);
  window.addEventListener("resize", drawRadarFrame);

  canvas.addEventListener("click", (e) => {
    const rect = canvas.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const py = e.clientY - rect.top;
    const hit = state.beacons.find((b) => Math.hypot(b.x - px, b.y - py) <= 14);
    if (hit) selectHackathon(hit.id);
  });

  function tick() {
    if (!state.reducedMotion) {
      state.orbitAngle += 0.0028;
    }
    drawRadarFrame();
    if (!state.reducedMotion) {
      window.requestAnimationFrame(tick);
    }
  }
  tick();
}

function bindEvents() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.tab = btn.dataset.tab || "all";
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("is-active", b === btn));
      fetchHackathons();
    });
  });

  document.querySelectorAll(".pill-btn[data-scope]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.scope = btn.dataset.scope || "all";
      document.querySelectorAll(".pill-btn[data-scope]").forEach((b) => b.classList.toggle("is-active", b === btn));
      fetchHackathons();
    });
  });

  document.getElementById("search-input").addEventListener("input", (e) => {
    state.query = e.target.value;
    fetchHackathons();
  });
  document.getElementById("skill-select").addEventListener("change", (e) => {
    state.skill = e.target.value;
    fetchHackathons();
  });
  document.getElementById("solo-check").addEventListener("change", (e) => {
    state.soloOnly = e.target.checked;
    fetchHackathons();
  });
  document.getElementById("cert-check").addEventListener("change", (e) => {
    state.certOnly = e.target.checked;
    fetchHackathons();
  });
  document.getElementById("exam-check").addEventListener("change", (e) => {
    state.excludeExams = e.target.checked;
    fetchHackathons();
  });

  document.getElementById("run-scan-btn").addEventListener("click", async () => {
    const btn = document.getElementById("run-scan-btn");
    btn.textContent = "Scanning...";
    try {
      await fetch("/api/scan/run?live=true", { method: "POST" });
      await fetchHackathons();
      await fetchRoadmap();
    } finally {
      btn.textContent = "Verify & Scan Now";
    }
  });

  document.getElementById("tracker-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.selectedId) return;
    const payload = {
      tracker_status: document.getElementById("trk-status").value,
      github_url: document.getElementById("trk-github").value,
      live_url: document.getElementById("trk-live").value,
      pdf_url: document.getElementById("trk-pdf").value,
      notes: document.getElementById("trk-notes").value,
    };
    const resp = await fetch(`/api/hackathons/${state.selectedId}/tracker`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (resp.ok) {
      document.getElementById("trk-feedback").textContent = "Saved to SQLite WAL.";
      await fetchHackathons();
      await fetchRoadmap();
    }
  });

  document.getElementById("exam-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      title: document.getElementById("exam-title").value,
      starts_ist: document.getElementById("exam-start").value,
      ends_ist: document.getElementById("exam-end").value,
    };
    const resp = await fetch("/api/exams", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (resp.ok) {
      document.getElementById("exam-title").value = "";
      await fetchExams();
      await fetchHackathons();
    }
  });

  document.querySelectorAll(".cmd-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const cmd = btn.dataset.cmd || "/today";
      const resp = await fetch("/api/telegram/command", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command: cmd }),
      });
      const data = await resp.json();
      document.getElementById("telegram-console").textContent = data.reply;
    });
  });

  document.getElementById("send-telegram-btn").addEventListener("click", async () => {
    const resp = await fetch("/api/telegram/send-digest", { method: "POST" });
    const data = await resp.json();
    document.getElementById("telegram-console").textContent = `${data.message}\n\n${data.preview || ""}`;
  });

  document.getElementById("email-digest-btn").addEventListener("click", async () => {
    const resp = await fetch("/api/digest/email-preview");
    const data = await resp.json();
    document.getElementById("telegram-console").textContent = `Subject: ${data.subject}\nRecipient: ${data.recipient}\n\n${data.body_text}`;
  });
}

window.addEventListener("DOMContentLoaded", async () => {
  initThemeSwitcher();
  updateIstClock();
  window.setInterval(updateIstClock, 1000);
  bindEvents();
  startRadarAnimation();
  await Promise.all([fetchHackathons(), fetchRoadmap(), fetchExams(), fetchTelegramPreview()]);
});
