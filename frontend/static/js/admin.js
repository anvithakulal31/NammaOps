/* Admin Dashboard & Operations Copilot AI Assistant */
let dailyChartInst = null;
let weeklyChartInst = null;
let monthlyChartInst = null;

function esc(val) {
  return String(val ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function showAdminSection(name, btn) {
  document.querySelectorAll(".section-panel").forEach((s) => s.classList.remove("active"));
  document.getElementById(`sec-${name}`).classList.add("active");
  document.querySelectorAll(".sidebar .nav-item").forEach((n) => n.classList.remove("active"));
  if (btn) btn.classList.add("active");
  document.getElementById("adminSidebar").classList.remove("open");

  if (name === "overview") loadOverview();
  if (name === "inventory") loadInventory(false);
  if (name === "orders") loadOrders();
  if (name === "billing") loadInvoices();
  if (name === "payments") loadPayments();
  if (name === "analytics") loadAnalytics();
  if (name === "customers") loadCustomers();
  if (name === "print") loadPrintCenter();
  if (name === "logs") loadAgentLogs();
  if (name === "assistant") loadAdminChatHistory();
}

async function logoutUser() {
  await fetch("/api/auth/logout", { method: "POST" });
  window.location.href = "/login";
}

async function changeAdminLanguage(lang) {
  applyLanguageStrings(lang);
  await fetch("/api/assistant/language", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ language: lang }),
  });
}

async function loadOverview() {
  const res = await fetch("/api/admin/overview");
  if (!res.ok) return;
  const data = await res.json();
  const c = data.cards;

  const cards = [
    ["Total Products", c.total_products, "kpi-accent"],
    ["Total Stock", c.total_stock, "kpi-accent"],
    ["Total Orders", c.total_orders, "kpi-accent"],
    ["Pending Orders", c.pending_orders, "kpi-warn"],
    ["Total Customers", c.total_customers, "kpi-accent"],
    ["Today's Sales", `${c.todays_sales} units`, "kpi-accent"],
    ["Today's Revenue", `₹${c.todays_revenue.toFixed(2)}`, "kpi-accent"],
    ["Monthly Turnover", `₹${c.monthly_turnover.toFixed(2)}`, "kpi-accent"],
    ["Low Stock Alerts", c.low_stock_alerts, c.low_stock_alerts > 0 ? "kpi-warn" : "kpi-accent"],
    ["Pending Payments", `${c.pending_payments_count} (₹${c.pending_payments_amount.toFixed(0)})`, c.pending_payments_count > 0 ? "kpi-warn" : "kpi-accent"],
  ];

  document.getElementById("overviewCards").innerHTML = cards
    .map(([lbl, val, cls]) => `<div class="kpi-card ${cls}"><div class="kpi-label">${lbl}</div><div class="kpi-value">${val}</div></div>`)
    .join("");

  // Populate shop selector in Inventory tab
  const shopSel = document.getElementById("prodShopId");
  if (shopSel && data.shops) {
    const prevProdShop = shopSel.value;
    shopSel.innerHTML = data.shops.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
    if (prevProdShop && data.shops.some((s) => String(s.id) === prevProdShop)) shopSel.value = prevProdShop;
  }
  const shopFilter = document.getElementById("invShopFilter");
  if (shopFilter && data.shops) {
    const prev = shopFilter.value;
    shopFilter.innerHTML = `<option value="">All Shops</option>` + data.shops.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
    shopFilter.value = prev;
  }

  renderChart("dailyChart", "bar", data.charts.daily.labels, data.charts.daily.values, "Daily Revenue (₹)", (inst) => (dailyChartInst = inst), dailyChartInst);
  renderChart("weeklyChart", "line", data.charts.weekly.labels, data.charts.weekly.values, "Weekly Revenue (₹)", (inst) => (weeklyChartInst = inst), weeklyChartInst);
  renderChart("monthlyChart", "bar", data.charts.monthly.labels, data.charts.monthly.values, "Monthly Turnover (₹)", (inst) => (monthlyChartInst = inst), monthlyChartInst);

  document.getElementById("invStatusSummary").innerHTML = (data.inventory_status || [])
    .map((s) => `<span class="badge ${s.stock_status === "in_stock" ? "badge-ok" : "badge-warn"}" style="margin-right:6px;">${esc(s.stock_status)}: ${s.count}</span>`)
    .join("");

  document.getElementById("topProductsList").innerHTML = (data.top_products || [])
    .map((p) => `<div style="display:flex; justify-content:space-between; padding:6px 0; border-bottom:1px solid #e2e8f0;"><span><strong>${esc(p.name)}</strong> (${p.units_sold} sold)</span><span>₹${Number(p.revenue).toFixed(2)}</span></div>`)
    .join("");

  document.getElementById("recentOrdersBody").innerHTML = (data.recent_orders || [])
    .map(
      (o) => `<tr><td><strong>${esc(o.order_number)}</strong></td><td>${esc(o.customer_name)}</td><td>${esc(o.shop_name)}</td><td><span class="badge badge-info">${esc(o.status)}</span></td><td>₹${Number(o.total_amount).toFixed(2)}</td><td>${esc(String(o.order_date).slice(0, 16))}</td></tr>`
    )
    .join("");
}

function renderChart(canvasId, type, labels, values, label, setter, existing) {
  const ctx = document.getElementById(canvasId);
  if (!ctx || typeof Chart === "undefined") return;
  if (existing) existing.destroy();
  const inst = new Chart(ctx, {
    type,
    data: {
      labels,
      datasets: [
        {
          label,
          data: values,
          backgroundColor: type === "line" ? "rgba(16, 185, 129, 0.22)" : "rgba(16, 185, 129, 0.75)",
          borderColor: "#34d399",
          borderWidth: 2,
          fill: type === "line",
          tension: 0.3,
        },
      ],
    },
    options: {
      responsive: true,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: "#cbd5e1" }, grid: { color: "rgba(148,163,184,0.14)" } },
        y: { beginAtZero: true, ticks: { color: "#cbd5e1" }, grid: { color: "rgba(148,163,184,0.14)" } },
      },
    },
  });
  setter(inst);
}

// Notifications
async function loadNotifications() {
  const res = await fetch("/api/admin/notifications");
  if (!res.ok) return;
  const data = await res.json();
  const unread = (data.notifications || []).filter((n) => !n.is_read).length;
  document.getElementById("notifBadge").textContent = unread;
  document.getElementById("notificationsList").innerHTML =
    (data.notifications || [])
      .map(
        (n) => `<div style="padding:8px 0; border-bottom:1px solid #e2e8f0;"><strong>${esc(n.title)}</strong> — ${esc(n.message)} <small style="color:#64748b;">(${esc(String(n.created_at).slice(0, 16))})</small></div>`
      )
      .join("") || "<p>No alerts.</p>";
}

function toggleNotificationsDrawer() {
  const el = document.getElementById("notificationsDrawer");
  el.style.display = el.style.display === "none" ? "block" : "none";
}

async function markAllRead() {
  await fetch("/api/admin/notifications/read-all", { method: "POST" });
  loadNotifications();
}

// Global Search
async function runGlobalSearch() {
  const q = document.getElementById("globalSearchInput").value.trim();
  const box = document.getElementById("globalSearchResults");
  if (!q) {
    box.classList.remove("show");
    return;
  }
  const res = await fetch(`/api/admin/search?q=${encodeURIComponent(q)}`);
  const d = await res.json();
  const sections = [
    ["Products", d.products, (x) => `${x.name} (${x.sku}) — Qty: ${x.available_quantity}, ₹${x.selling_price}`],
    ["Customers", d.customers, (x) => `${x.name} (${x.email})`],
    ["Orders", d.orders, (x) => `${x.order_number} — ${x.status} (₹${x.total_amount})`],
    ["Invoices", d.invoices, (x) => `${x.invoice_number} — ₹${x.total_amount}`],
    ["Payments", d.payments, (x) => `${x.transaction_ref} — ${x.payment_status} (₹${x.amount})`],
  ];
  let html = "";
  sections.forEach(([title, arr, fmt]) => {
    if (arr && arr.length) {
      html += `<div style="margin-bottom:8px;"><div style="font-size:0.75rem; font-weight:700; color:#34d399;">${title}</div>`;
      html += arr.map((x) => `<div style="padding:4px 6px; font-size:0.84rem; border-bottom:1px solid #f1f5f9;">${esc(fmt(x))}</div>`).join("");
      html += `</div>`;
    }
  });
  box.innerHTML = html || "<div style='font-size:0.85rem; color:#64748b;'>No matching records.</div>";
  box.classList.add("show");
}

// AI Assistant
async function loadAdminChatHistory() {
  const res = await fetch("/api/assistant/history?session_id=admin_main");
  if (!res.ok) return;
  const data = await res.json();
  const box = document.getElementById("adminChatMessages");
  if (!data.messages || !data.messages.length) {
    box.innerHTML = `<div class="chat-bubble chat-ai"><span class="agent-tag">BusinessOperationsAgent</span>Hello! I am your NammaOps AI Assistant. Speak, type, or upload a file/image to manage inventory, orders, billing, payments, and reports.</div>`;
    return;
  }
  box.innerHTML = data.messages
    .map((m) =>
      m.sender === "user"
        ? `<div class="chat-bubble chat-user">${esc(m.message)}</div>`
        : `<div class="chat-bubble chat-ai">${m.agent_used ? `<span class="agent-tag">${esc(m.agent_used)}</span><br/>` : ""}${esc(m.message)}</div>`
    )
    .join("");
  box.scrollTop = box.scrollHeight;
}

function sendSuggestedCmd(text) {
  document.getElementById("adminChatInput").value = text;
  sendAdminChat();
}

async function sendAdminChat() {
  const input = document.getElementById("adminChatInput");
  const fileEl = document.getElementById("adminAssistantFile");
  const msg = input.value.trim();
  const file = fileEl.files[0];
  if (!msg && !file) return;

  const box = document.getElementById("adminChatMessages");
  box.innerHTML += `<div class="chat-bubble chat-user">${esc(msg || file.name)}</div>`;
  input.value = "";
  box.scrollTop = box.scrollHeight;

  const lang = document.getElementById("adminLanguage").value;
  let res;
  if (file) {
    const fd = new FormData();
    fd.append("message", msg);
    fd.append("language", lang);
    fd.append("session_id", "admin_main");
    fd.append("file", file);
    res = await fetch("/api/assistant/chat", { method: "POST", body: fd });
    fileEl.value = "";
  } else {
    res = await fetch("/api/assistant/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: msg, language: lang, session_id: "admin_main" }),
    });
  }

  const data = await res.json();
  let extraHtml = "";
  if (data.confirmation && data.confirmation.requires_confirmation) {
    const tk = esc(data.confirmation.action_token);
    const previewSnippet = data.confirmation.preview_html
      ? `<div style="margin-top:8px; max-height:240px; overflow-y:auto; border:1px solid #cbd5e1; border-radius:8px; background:#fff; padding:8px;">${data.confirmation.preview_html}</div>`
      : "";
    extraHtml += `<div class="confirm-card" id="conf-${tk}">
      <strong>Owner Confirmation Required:</strong> ${esc(data.confirmation.summary)}<br/>
      ${previewSnippet}
      <div style="display:flex; gap:8px; margin-top:8px;">
        <button class="btn btn-success btn-sm" onclick="handleConfirm('${tk}', true)">Confirm &amp; Execute</button>
        <button class="btn btn-danger btn-sm" onclick="handleConfirm('${tk}', false)">Cancel</button>
      </div>
    </div>`;
  }

  (data.tool_results || []).forEach((tr) => {
    if (tr.result && tr.result.download_url) {
      extraHtml += `<div style="margin-top:8px;"><a class="btn btn-primary btn-sm" href="${esc(tr.result.download_url)}" target="_blank">⬇ Download File</a></div>`;
    }
  });

  box.innerHTML += `<div class="chat-bubble chat-ai"><span class="agent-tag">${esc(data.agent_used || "Orchestrator")} • ${esc(data.mode || "")}</span><br/>${esc(data.reply || data.error)}${extraHtml}</div>`;
  box.scrollTop = box.scrollHeight;

  if (document.getElementById("voiceReplyToggle").checked && (data.spoken_reply || data.reply)) {
    speakText(data.spoken_reply || data.reply, lang);
  }
  if (data.navigate_to) {
    navigateAdminToSection(data.navigate_to);
    showVoiceNoteBanner(msg, data);
  }
  loadOverview();
  loadNotifications();
}

let lastSpokenVoiceNote = "";
let lastSpokenLang = "en";
let voiceRecognitionInst = null;

function navigateAdminToSection(sectionName) {
  if (!sectionName || !document.getElementById(`sec-${sectionName}`)) return;
  const navBtn = Array.from(document.querySelectorAll(".sidebar .nav-item")).find((b) =>
    (b.getAttribute("onclick") || "").includes(`'${sectionName}'`)
  );
  showAdminSection(sectionName, navBtn);
}

function showVoiceNoteBanner(heardQuery, data) {
  const banner = document.getElementById("voiceNoteBanner");
  if (!banner) return;
  banner.style.display = "block";
  document.getElementById("voiceBannerTitle").textContent = `${data.agent_used || "NammaOps AI"} • Voice Note`;
  const navBadge = document.getElementById("voiceNavBadge");
  if (data.navigate_to) {
    navBadge.style.display = "inline-block";
    navBadge.textContent = `Opened: ${data.navigate_to.toUpperCase()}`;
  } else {
    navBadge.style.display = "none";
  }
  document.getElementById("voiceHeardLine").textContent = heardQuery ? `Command: "${heardQuery}"` : "";
  document.getElementById("voiceReplyText").textContent = data.reply || data.error || "";

  let extras = "";
  if (data.confirmation && data.confirmation.requires_confirmation) {
    const tk = esc(data.confirmation.action_token);
    const previewSnippet = data.confirmation.preview_html
      ? `<div style="margin-top:8px; max-height:220px; overflow-y:auto; border:1px solid rgba(52,211,153,0.3); border-radius:8px; background:#fff; padding:8px;">${data.confirmation.preview_html}</div>`
      : "";
    extras += `<div class="confirm-card" id="vconf-${tk}">
      <strong>Owner Confirmation Required:</strong> ${esc(data.confirmation.summary)}<br/>
      ${previewSnippet}
      <div style="display:flex; gap:8px; margin-top:8px;">
        <button class="btn btn-success btn-sm" onclick="handleBannerConfirm('${tk}', true)">Confirm &amp; Execute</button>
        <button class="btn btn-danger btn-sm" onclick="handleBannerConfirm('${tk}', false)">Cancel</button>
      </div>
    </div>`;
  }
  (data.tool_results || []).forEach((tr) => {
    if (tr.result && tr.result.download_url) {
      extras += `<a class="btn btn-primary btn-sm" style="margin-top:6px;" href="${esc(tr.result.download_url)}" target="_blank">⬇ Download File</a> `;
    }
  });
  document.getElementById("voiceBannerExtras").innerHTML = extras;

  const replayBtn = document.getElementById("replayVoiceBtn");
  const stopBtn = document.getElementById("stopVoiceBtn");
  if (data.spoken_reply || data.reply) {
    lastSpokenVoiceNote = data.spoken_reply || data.reply;
    lastSpokenLang = document.getElementById("adminLanguage").value;
    replayBtn.style.display = "inline-flex";
    stopBtn.style.display = "inline-flex";
  }
}

async function handleBannerConfirm(token, approve) {
  const res = await fetch("/api/assistant/confirm", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action_token: token, approve }),
  });
  const data = await res.json();
  const card = document.getElementById(`vconf-${token}`);
  if (card) {
    if (data.ok && data.result && data.result.print_html) {
      card.innerHTML = `<strong style="color:#34d399;">Print Job (${esc(data.result.status)}):</strong> ${esc(data.result.message)}`;
      if (data.result.trigger_browser_print) {
        triggerBrowserPrint(data.result.print_html, data.result.copies || 1);
      }
      speakText(data.result.message || "Print job submitted.", document.getElementById("adminLanguage").value);
    } else {
      const msg = data.ok ? (data.result?.message || data.summary || "Action executed.") : (data.error || "Action failed.");
      card.innerHTML = `<strong style="color:${data.ok ? "#34d399" : "#f87171"};">${approve ? "Executed" : "Cancelled"}:</strong> ${esc(msg)}`;
      speakText(msg, document.getElementById("adminLanguage").value);
    }
  }
  loadOverview();
}

function playListenChime() {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(660, ctx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(880, ctx.currentTime + 0.12);
    gain.gain.setValueAtTime(0.08, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.16);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.17);
  } catch (_) {}
}

function setListeningState(active) {
  const topBtn = document.getElementById("globalVoiceBtn");
  const fab = document.getElementById("voiceFabBtn");
  const wave = document.getElementById("voiceWaveIndicator");
  if (topBtn) {
    topBtn.classList.toggle("listening", active);
    topBtn.textContent = active ? "🎙️ Listening..." : "🎙️ Voice Copilot";
  }
  if (fab) fab.classList.toggle("listening", active);
  if (wave) wave.classList.toggle("active", active);
}

async function runGlobalVoiceQuery(spokenText) {
  const lang = document.getElementById("adminLanguage").value;
  const res = await fetch("/api/assistant/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message: spokenText, language: lang, session_id: "admin_main" }),
  });
  const data = await res.json();

  // Keep AI Assistant chat pane in sync
  const box = document.getElementById("adminChatMessages");
  if (box) {
    box.innerHTML += `<div class="chat-bubble chat-user">${esc(spokenText)}</div>`;
    box.innerHTML += `<div class="chat-bubble chat-ai"><span class="agent-tag">${esc(data.agent_used || "Orchestrator")}</span><br/>${esc(data.reply || data.error)}</div>`;
  }

  // Navigate automatically to the target dashboard page!
  if (data.navigate_to) {
    navigateAdminToSection(data.navigate_to);
  }
  showVoiceNoteBanner(spokenText, data);
  speakText(data.spoken_reply || data.reply || data.error || "Done.", lang);
  loadOverview();
  loadNotifications();
}

let mediaRecorderInst = null;
let recordedAudioChunks = [];

function showVoiceFallbackBar(reasonText) {
  const banner = document.getElementById("voiceNoteBanner");
  banner.style.display = "block";
  document.getElementById("voiceBannerTitle").textContent = "Voice Copilot — Quick Command & Voice Note";
  document.getElementById("voiceHeardLine").textContent = reasonText;
  document.getElementById("voiceReplyText").textContent = "";
  const recBtnHtml = window.BACKEND_STT_AVAILABLE
    ? `<button id="recordAudioBtn" class="btn btn-secondary btn-sm" onclick="toggleAudioRecording()">🔴 Record Audio</button>`
    : `<span class="pill-badge" title="Windows built-in dictation">💡 Press Win + H to dictate into box</span>`;
  document.getElementById("voiceBannerExtras").innerHTML = `
    <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-top:6px;">
      <input id="voiceFallbackInput" class="form-control" style="flex:1; min-width:220px;" placeholder="Press Win+H to speak or type command (e.g. What are the pending bills?)" onkeydown="if(event.key==='Enter') submitVoiceFallbackInput()" />
      <button class="btn btn-primary btn-sm" onclick="submitVoiceFallbackInput()">Run &amp; Speak</button>
      ${recBtnHtml}
    </div>
    <div style="display:flex; gap:6px; flex-wrap:wrap; margin-top:8px;">
      <button class="chip-btn" onclick="runGlobalVoiceQuery('What are the pending bills?')">Pending bills</button>
      <button class="chip-btn" onclick="runGlobalVoiceQuery('Which products are running out of stock?')">Low stock</button>
      <button class="chip-btn" onclick="runGlobalVoiceQuery('Generate the invoice for order 105.')">Invoice 105</button>
      <button class="chip-btn" onclick="runGlobalVoiceQuery('Show me today\\'s total sales.')">Today\\'s sales</button>
      <button class="chip-btn" onclick="runGlobalVoiceQuery('Print today\\'s sales report.')">Print sales report</button>
    </div>
  `;
  const inp = document.getElementById("voiceFallbackInput");
  if (inp) inp.focus();
}

function submitVoiceFallbackInput() {
  const inp = document.getElementById("voiceFallbackInput");
  const txt = inp ? inp.value.trim() : "";
  if (txt) runGlobalVoiceQuery(txt);
}

async function toggleAudioRecording() {
  const btn = document.getElementById("recordAudioBtn");
  if (mediaRecorderInst && mediaRecorderInst.state === "recording") {
    mediaRecorderInst.stop();
    if (btn) btn.textContent = "⏳ Transcribing...";
    return;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    return showVoiceFallbackBar("Microphone capture unavailable in this browser. Type or tap a preset below:");
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    recordedAudioChunks = [];
    mediaRecorderInst = new MediaRecorder(stream);
    mediaRecorderInst.ondataavailable = (ev) => {
      if (ev.data.size > 0) recordedAudioChunks.push(ev.data);
    };
    mediaRecorderInst.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      const blob = new Blob(recordedAudioChunks, { type: "audio/webm" });
      const fd = new FormData();
      fd.append("audio", blob, "voice_cmd.webm");
      fd.append("language", document.getElementById("adminLanguage").value);
      const res = await fetch("/api/assistant/transcribe", { method: "POST", body: fd });
      const d = await res.json();
      if (res.ok && d.ok && d.transcript) {
        runGlobalVoiceQuery(d.transcript);
      } else {
        showVoiceFallbackBar(d.error || "Could not transcribe audio offline. Type or tap a quick command below:");
      }
    };
    mediaRecorderInst.start();
    if (btn) btn.textContent = "⏹️ Stop Recording";
  } catch (err) {
    showVoiceFallbackBar(`Mic permission/device error (${err.message}). Type or tap a preset command below:`);
  }
}

function startGlobalVoiceAssistant() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    showVoiceFallbackBar("Browser speech recognition is unavailable here. Type or tap a command below — I will navigate & speak the answer!");
    return;
  }

  if (voiceRecognitionInst) {
    try { voiceRecognitionInst.stop(); } catch (_) {}
  }

  const lang = document.getElementById("adminLanguage").value;
  const rec = new SpeechRecognition();
  voiceRecognitionInst = rec;
  rec.lang = (window.OPS_I18N[lang] || window.OPS_I18N.en).bcp47;
  rec.interimResults = false;
  rec.maxAlternatives = 1;

  stopSpeaking();
  playListenChime();
  setListeningState(true);

  const banner = document.getElementById("voiceNoteBanner");
  banner.style.display = "block";
  document.getElementById("voiceBannerTitle").textContent = "Voice Copilot Listening...";
  document.getElementById("voiceHeardLine").textContent = "Speak any command (e.g., 'What are the pending bills?', 'Add 50 blue pens', 'Print invoice 105')...";
  document.getElementById("voiceReplyText").textContent = "";
  document.getElementById("voiceBannerExtras").innerHTML = "";

  rec.onresult = (ev) => {
    setListeningState(false);
    const transcript = ev.results[0][0].transcript;
    runGlobalVoiceQuery(transcript);
  };
  rec.onerror = (ev) => {
    setListeningState(false);
    const errReason = ev.error === "network"
      ? "Browser cloud speech service hit a network error (common offline or in Edge/Brave). Type or tap a quick command below — Copilot will still open the page & speak the voice note!"
      : `Speech input error (${ev.error}). Type or tap a command below:`;
    showVoiceFallbackBar(errReason);
  };
  rec.onend = () => {
    setListeningState(false);
    voiceRecognitionInst = null;
  };
  rec.start();
}

function replayLastVoiceNote() {
  if (lastSpokenVoiceNote) {
    speakText(lastSpokenVoiceNote, lastSpokenLang);
  }
}

function stopSpeaking() {
  if ("speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
  const wave = document.getElementById("voiceWaveIndicator");
  if (wave) wave.classList.remove("active");
}

async function handleConfirm(token, approve) {
  const res = await fetch("/api/assistant/confirm", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action_token: token, approve }),
  });
  const data = await res.json();
  const card = document.getElementById(`conf-${token}`);
  if (card) {
    if (data.ok && data.result && data.result.print_html) {
      card.innerHTML = `<strong style="color:#047857;">Print Job Status (${esc(data.result.status)}):</strong> ${esc(data.result.message)}`;
      if (data.result.trigger_browser_print) {
        triggerBrowserPrint(data.result.print_html, data.result.copies || 1);
      }
    } else {
      card.innerHTML = data.ok
        ? `<strong style="color:#047857;">${approve ? "Executed" : "Cancelled"}:</strong> ${esc(data.result?.message || data.summary || JSON.stringify(data.result))}`
        : `<strong style="color:#b91c1c;">Failed:</strong> ${esc(data.error || data.result?.error)}`;
    }
  }
  loadOverview();
}

function startAdminVoice() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    showVoiceFallbackBar("Browser speech recognition unavailable. Type your command below:");
    return;
  }
  const lang = document.getElementById("adminLanguage").value;
  const rec = new SpeechRecognition();
  rec.lang = (window.OPS_I18N[lang] || window.OPS_I18N.en).bcp47;
  rec.onresult = (ev) => {
    document.getElementById("adminChatInput").value = ev.results[0][0].transcript;
    sendAdminChat();
  };
  rec.onerror = (ev) => {
    showVoiceFallbackBar(
      ev.error === "network"
        ? "Browser cloud speech service hit a network error. Type or tap a command below — Copilot will still navigate & play the voice note!"
        : `Speech error (${ev.error}). Type your command below:`
    );
  };
  rec.start();
}

function speakText(text, lang) {
  if (!("speechSynthesis" in window) || !text) return;
  window.speechSynthesis.cancel();
  const cleanText = String(text).replace(/Rs\./gi, "Rupees ").replace(/₹/g, "Rupees ").replace(/\s+/g, " ").trim();
  const u = new SpeechSynthesisUtterance(cleanText.slice(0, 700));
  u.lang = (window.OPS_I18N[lang] || window.OPS_I18N.en).bcp47;
  u.rate = 1.0;
  const wave = document.getElementById("voiceWaveIndicator");
  u.onstart = () => { if (wave) wave.classList.add("active"); };
  u.onend = () => { if (wave) wave.classList.remove("active"); };
  u.onerror = () => { if (wave) wave.classList.remove("active"); };
  window.speechSynthesis.speak(u);
}

// Inventory & Stocks CRUD
let inventoryItemsCache = [];

function showInventoryAlert(msg, isError = false) {
  const el = document.getElementById("inventoryAlert");
  if (!el) return;
  el.textContent = msg;
  el.className = `alert show ${isError ? "alert-error" : "alert-success"}`;
}

async function loadInventory(lowOnly = false) {
  const shopSel = document.getElementById("prodShopId");
  if (shopSel && !shopSel.options.length) {
    await refreshAdminShops();
  }
  const q = document.getElementById("invFilterInput").value.trim();
  const shopFilterId = document.getElementById("invShopFilter")?.value || "";
  const res = await fetch(`/api/admin/inventory?q=${encodeURIComponent(q)}&low_only=${lowOnly}`);
  const data = await res.json();

  let items = data.items || [];
  if (shopFilterId) {
    items = items.filter((it) => String(it.shop_id) === String(shopFilterId));
  }
  inventoryItemsCache = items;

  // Stock Summary KPIs
  const totalSkus = items.length;
  const totalUnits = items.reduce((acc, x) => acc + Number(x.available_quantity || 0), 0);
  const inStockCnt = items.filter((x) => x.stock_status === "in_stock").length;
  const lowCnt = items.filter((x) => x.stock_status === "low_stock").length;
  const outCnt = items.filter((x) => x.stock_status === "out_of_stock").length;
  const stockValue = items.reduce((acc, x) => acc + Number(x.available_quantity || 0) * Number(x.selling_price || 0), 0);

  const kpiGrid = document.getElementById("stockKpiGrid");
  if (kpiGrid) {
    kpiGrid.innerHTML = [
      ["Active SKUs", totalSkus, "kpi-accent"],
      ["Total Stock Units", totalUnits, "kpi-accent"],
      ["In Stock Items", inStockCnt, "kpi-accent"],
      ["Low Stock Items", lowCnt, lowCnt > 0 ? "kpi-warn" : "kpi-accent"],
      ["Out of Stock", outCnt, outCnt > 0 ? "kpi-warn" : "kpi-accent"],
      ["Retail Stock Value", `₹${stockValue.toFixed(0)}`, "kpi-accent"],
    ]
      .map(([lbl, val, cls]) => `<div class="kpi-card ${cls}"><div class="kpi-label">${lbl}</div><div class="kpi-value">${val}</div></div>`)
      .join("");
  }

  const restock = data.restock?.restock_needed || [];
  document.getElementById("restockBanner").innerHTML = restock.length
    ? `<div class="alert alert-error show" style="background:rgba(120,53,15,0.45); color:#fde68a; border-color:rgba(251,191,36,0.5);"><strong>AI Restock Recommendations:</strong> ${restock.map((r) => `${esc(r.product_name)} (${r.available_quantity} left → order +${r.recommended_restock_qty})`).join(" | ")}</div>`
    : "";

  const fast = data.restock?.fast_moving || [];
  const slow = data.restock?.slow_moving || [];
  const velEl = document.getElementById("velocityBanner");
  if (velEl) {
    velEl.innerHTML = (fast.length || slow.length)
      ? `<div style="display:flex; gap:12px; flex-wrap:wrap; font-size:0.82rem; color:#d1fae5; padding:8px 12px; border-radius:10px; background:rgba(16,185,129,0.1); border:1px solid rgba(52,211,153,0.25);">
          <span><strong>⚡ Fast-Moving:</strong> ${fast.map((f) => `${esc(f.product)} (${f.sold_units} sold)`).join(", ") || "None"}</span>
          <span><strong>🐢 Slow-Moving:</strong> ${slow.map((s) => `${esc(s.product)} (${s.sold_units} sold)`).join(", ") || "None"}</span>
        </div>`
      : "";
  }

  document.getElementById("inventoryBody").innerHTML = items.length
    ? items
        .map(
          (i) => `<tr>
        <td><code>${esc(i.sku)}</code></td>
        <td><strong>${esc(i.name)}</strong></td>
        <td>${esc(i.category)}</td>
        <td>${esc(i.shop_name)}</td>
        <td>${esc(i.shop_location_bin || "Main Shelf")}</td>
        <td>₹${i.purchase_price}</td>
        <td>₹${i.selling_price}</td>
        <td><strong>${i.available_quantity}</strong> ${esc(i.unit)}</td>
        <td>${i.reorder_threshold}</td>
        <td><span class="badge ${i.stock_status === "in_stock" ? "badge-ok" : i.stock_status === "low_stock" ? "badge-warn" : "badge-danger"}">${esc(i.stock_status)}</span></td>
        <td>
          <div style="display:flex; gap:4px; flex-wrap:wrap;">
            <button class="btn btn-secondary btn-sm" onclick="adjustStock(${i.product_id}, ${Math.max(0, Number(i.available_quantity) - 1)})">-1</button>
            <button class="btn btn-secondary btn-sm" onclick="adjustStock(${i.product_id}, ${Number(i.available_quantity) + 10})">+10</button>
            <button class="btn btn-primary btn-sm" onclick="openEditStock(${i.product_id})">✏️ Edit</button>
            <button class="btn btn-danger btn-sm" onclick="removeProduct(${i.product_id})">Delete</button>
          </div>
        </td>
      </tr>`
        )
        .join("")
    : `<tr><td colspan="11" style="text-align:center; padding:18px; color:var(--muted);">No stocks added for your store yet. Use <strong>Add New Product to Stock</strong> above to add your first item!</td></tr>`;
}

document.getElementById("addProductForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const selectedShop = document.getElementById("prodShopId").value;
  const payload = {
    name: document.getElementById("prodName").value,
    category: document.getElementById("prodCategory").value,
    shop_id: selectedShop || undefined,
    purchase_price: document.getElementById("prodBuyPrice").value,
    selling_price: document.getElementById("prodSellPrice").value,
    available_quantity: document.getElementById("prodQty").value,
    unit: document.getElementById("prodUnit")?.value || "pcs",
    gst_rate: document.getElementById("prodGst")?.value || 18,
    reorder_threshold: document.getElementById("prodThreshold")?.value || 15,
    shop_location_bin: document.getElementById("prodBin").value,
  };
  const res = await fetch("/api/admin/inventory", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const d = await res.json();
  if (res.ok && d.ok) {
    e.target.reset();
    if (selectedShop) document.getElementById("prodShopId").value = selectedShop;
    if (document.getElementById("prodUnit")) document.getElementById("prodUnit").value = "pcs";
    if (document.getElementById("prodGst")) document.getElementById("prodGst").value = "18";
    if (document.getElementById("prodThreshold")) document.getElementById("prodThreshold").value = "15";
    if (document.getElementById("prodBin")) document.getElementById("prodBin").value = "Main Shelf";
    showInventoryAlert(`Added "${payload.name}" (SKU: ${d.sku}) to inventory.`);
    loadInventory(false);
    loadOverview();
  } else {
    showInventoryAlert(d.error || "Could not add product.", true);
  }
});

async function refreshAdminShops(selectShopId = null) {
  const res = await fetch("/api/admin/shops");
  const d = await res.json().catch(() => ({}));
  if (!res.ok || !d.ok || !Array.isArray(d.shops)) return;
  const shopSel = document.getElementById("prodShopId");
  if (shopSel) {
    const prev = selectShopId ? String(selectShopId) : shopSel.value;
    shopSel.innerHTML = d.shops.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
    if (prev && d.shops.some((s) => String(s.id) === prev)) shopSel.value = prev;
  }
  const shopFilter = document.getElementById("invShopFilter");
  if (shopFilter) {
    const prevF = shopFilter.value;
    shopFilter.innerHTML = `<option value="">All Shops</option>` + d.shops.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
    shopFilter.value = prevF;
  }
}

function toggleAddShopForm(forceState = null) {
  const card = document.getElementById("addShopCard");
  if (!card) return;
  const show = forceState !== null ? forceState : card.style.display === "none";
  card.style.display = show ? "block" : "none";
  if (show) document.getElementById("newShopName")?.focus();
}

document.getElementById("addShopForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    name: document.getElementById("newShopName").value.trim(),
    category: document.getElementById("newShopCategory").value.trim(),
    city: document.getElementById("newShopCity").value.trim(),
    address: document.getElementById("newShopAddress").value.trim(),
    phone: document.getElementById("newShopPhone").value.trim(),
  };
  const res = await fetch("/api/admin/shops", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const d = await res.json().catch(() => ({}));
  if (res.ok && d.ok) {
    e.target.reset();
    document.getElementById("newShopCategory").value = "General MSME";
    document.getElementById("newShopCity").value = "Bengaluru";
    document.getElementById("newShopAddress").value = "Bengaluru, India";
    toggleAddShopForm(false);
    await refreshAdminShops(d.shop?.id || null);
    showInventoryAlert(d.message || `Added shop "${payload.name}".`);
    loadOverview();
  } else {
    showInventoryAlert(d.error || "Could not create shop.", true);
  }
});

function openEditStock(pid) {
  const item = inventoryItemsCache.find((x) => x.product_id === pid);
  if (!item) return;
  document.getElementById("editProdId").value = item.product_id;
  document.getElementById("editProdTitle").textContent = `${item.name} (${item.sku})`;
  document.getElementById("editSellPrice").value = item.selling_price;
  document.getElementById("editBuyPrice").value = item.purchase_price;
  document.getElementById("editQty").value = item.available_quantity;
  document.getElementById("editThreshold").value = item.reorder_threshold;
  document.getElementById("editBin").value = item.shop_location_bin || "Main Shelf";
  document.getElementById("editStockCard").style.display = "block";
}

function closeEditStock() {
  document.getElementById("editStockCard").style.display = "none";
}

document.getElementById("editStockForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const pid = document.getElementById("editProdId").value;
  const payload = {
    selling_price: Number(document.getElementById("editSellPrice").value),
    purchase_price: Number(document.getElementById("editBuyPrice").value),
    available_quantity: Number(document.getElementById("editQty").value),
    reorder_threshold: Number(document.getElementById("editThreshold").value),
    shop_location_bin: document.getElementById("editBin").value.trim(),
  };
  const res = await fetch(`/api/admin/inventory/${pid}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const d = await res.json();
  if (res.ok && d.ok) {
    closeEditStock();
    showInventoryAlert("Stock & pricing updated in database.");
    loadInventory(false);
    loadOverview();
  } else {
    showInventoryAlert(d.error || "Could not update stock.", true);
  }
});

async function adjustStock(pid, newQty) {
  await fetch(`/api/admin/inventory/${pid}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ available_quantity: Math.max(0, newQty) }),
  });
  loadInventory(false);
  loadOverview();
}

async function quickRestock(pid, currentQty) {
  await adjustStock(pid, currentQty + 10);
}

async function removeProduct(pid) {
  if (!confirm("Delete this product from active inventory?")) return;
  await fetch(`/api/admin/inventory/${pid}`, { method: "DELETE" });
  showInventoryAlert("Product removed from active stock.");
  loadInventory(false);
  loadOverview();
}

// Orders
async function loadOrders() {
  const st = document.getElementById("orderStatusFilter").value;
  const res = await fetch(`/api/admin/orders?status=${encodeURIComponent(st)}`);
  const data = await res.json();
  document.getElementById("ordersBody").innerHTML = (data.orders || [])
    .map(
      (o) => `<tr>
        <td><strong>${esc(o.order_number)}</strong> (ID ${o.id})${o.is_delayed ? ' <span class="badge badge-danger">Delayed</span>' : ""}</td>
        <td>${esc(o.customer_name)}</td>
        <td>${esc(o.shop_name)}</td>
        <td>${(o.items || []).map((it) => `${it.quantity}× ${esc(it.product_name)}`).join(", ")}</td>
        <td>₹${Number(o.total_amount).toFixed(2)}</td>
        <td><span class="badge badge-info">${esc(o.status)}</span></td>
        <td>
          <div style="display:flex; gap:6px; align-items:center;">
            <select class="form-control" style="width:120px; padding:4px;" onchange="changeOrderStatus(${o.id}, this.value)">
              ${["pending", "confirmed", "completed", "cancelled"].map((s) => `<option value="${s}" ${o.status === s ? "selected" : ""}>${s}</option>`).join("")}
            </select>
            <button class="btn btn-secondary btn-sm" onclick="openQuickPrint('order_detail', '${o.id}')">🖨️</button>
          </div>
        </td>
      </tr>`
    )
    .join("");

  document.getElementById("bookingsBody").innerHTML = (data.bookings || [])
    .map(
      (b) => `<tr><td><strong>${esc(b.booking_code)}</strong></td><td>${esc(b.customer_name)}</td><td>${esc(b.product_name)}</td><td>${esc(b.shop_name)}</td><td>${b.quantity}</td><td>₹${Number(b.total_price).toFixed(2)}</td><td><span class="badge badge-info">${esc(b.status)}</span></td><td><button class="btn btn-secondary btn-sm" onclick="openQuickPrint('booking_confirmation', '${esc(b.booking_code)}')">🖨️</button></td></tr>`
    )
    .join("");
}

async function changeOrderStatus(oid, status) {
  await fetch(`/api/admin/orders/${oid}/status`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
  loadOrders();
  loadOverview();
}

function triggerDirectDownload(url, filename = "") {
  const a = document.createElement("a");
  a.href = url;
  a.download = filename || "";
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  setTimeout(() => a.remove(), 500);
}

// Billing & Invoices
async function loadInvoices() {
  const res = await fetch("/api/admin/invoices");
  const data = await res.json();
  document.getElementById("invoicesBody").innerHTML = (data.invoices || [])
    .map(
      (i) => `<tr>
        <td><strong>${esc(i.invoice_number)}</strong></td>
        <td>${esc(i.order_number)}</td>
        <td>${esc(i.customer_name)}</td>
        <td>₹${Number(i.subtotal).toFixed(2)}</td>
        <td>₹${Number(i.gst_amount).toFixed(2)}</td>
        <td><strong>₹${Number(i.total_amount).toFixed(2)}</strong></td>
        <td>${esc(i.shared_via || "Not shared")}</td>
        <td>
          ${i.pdf_filename
            ? `<a class="btn btn-secondary btn-sm" href="/api/files/invoices/${esc(i.pdf_filename)}" download="${esc(i.pdf_filename)}">⬇ PDF</a>`
            : `<button class="btn btn-secondary btn-sm" onclick="generateInvoiceForOrderId('${i.order_id}')">📄 Build PDF</button>`}
          <button class="btn btn-primary btn-sm" onclick="sendInvoiceEmail(${i.order_id})">Email</button>
          <button class="btn btn-secondary btn-sm" onclick="openQuickPrint('gst_invoice', '${i.order_id}')">🖨️ Print</button>
        </td>
      </tr>`
    )
    .join("");
}

async function generateInvoiceForOrderId(orderId, discountAmount = 0) {
  const box = document.getElementById("invoiceGenResult");
  const res = await fetch("/api/admin/invoices/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ order_id: orderId, discount_amount: discountAmount }),
  });
  const data = await res.json();
  if (!res.ok || !data.ok) {
    if (box) box.innerHTML = `<div class="alert alert-error show">${esc(data.error || "Invoice PDF generation failed.")}</div>`;
    return;
  }
  if (box) {
    box.innerHTML = `<div class="alert alert-success show">
      <strong>${esc(data.invoice_number)}</strong> generated (Total ₹${Number(data.total_amount).toFixed(2)}).
      <a class="btn btn-primary btn-sm" style="margin-left:10px;" href="${esc(data.download_url)}" download="${esc(data.pdf_filename)}">⬇ Download PDF</a>
    </div>`;
  }
  loadInvoices();
  triggerDirectDownload(data.download_url, data.pdf_filename);
}

async function generateInvoiceNow() {
  const order_id = document.getElementById("invOrderIdInput").value.trim();
  const discount_amount = document.getElementById("invDiscountInput").value || 0;
  await generateInvoiceForOrderId(order_id, discount_amount);
}

async function sendInvoiceEmail(orderId) {
  const res = await fetch(`/api/admin/invoices/${orderId}/send`, { method: "POST" });
  const data = await res.json();
  alert(data.ok ? `Sent to ${data.recipient}: ${data.email_status?.message}` : data.error);
  loadInvoices();
}

// Payments
async function loadPayments() {
  const res = await fetch("/api/admin/payments");
  const data = await res.json();
  document.getElementById("paymentSummaryRow").innerHTML = (data.summary || [])
    .map((s) => `<div class="kpi-card kpi-accent"><div class="kpi-label">${esc(s.payment_status)} (${s.count})</div><div class="kpi-value">₹${Number(s.total_amount).toFixed(2)}</div></div>`)
    .join("");

  document.getElementById("paymentsBody").innerHTML = (data.payments || [])
    .map(
      (p) => `<tr>
        <td><code>${esc(p.transaction_ref)}</code></td>
        <td>${esc(p.order_number)}</td>
        <td>${esc(p.customer_name)}</td>
        <td>₹${Number(p.amount).toFixed(2)}</td>
        <td>${esc(p.payment_method)}</td>
        <td><span class="badge ${p.payment_status === "paid" ? "badge-ok" : "badge-warn"}">${esc(p.payment_status)}</span></td>
        <td>
          ${p.payment_status !== "paid" ? `<button class="btn btn-success btn-sm" onclick="markPaid(${p.id})">Mark Paid</button>` : "Settled"}
          <button class="btn btn-secondary btn-sm" style="margin-left:4px;" onclick="openQuickPrint('payment_receipt', '${p.id}')">🖨️ Receipt</button>
        </td>
      </tr>`
    )
    .join("");
}

async function markPaid(pid) {
  await fetch(`/api/admin/payments/${pid}/mark-paid`, { method: "POST" });
  loadPayments();
  loadOverview();
}

// Analytics
async function loadAnalytics() {
  const res = await fetch("/api/admin/analytics");
  const d = await res.json();
  const cards = [
    ["Today's Turnover", `₹${d.today.revenue.toFixed(2)}`],
    ["Weekly Turnover", `₹${d.weekly.revenue.toFixed(2)}`],
    ["Monthly Turnover", `₹${d.monthly.revenue.toFixed(2)}`],
    ["Total Expenses", `₹${d.total_expenses.toFixed(2)}`],
    ["Net Estimated Profit", `₹${d.net_estimated_profit.toFixed(2)}`],
  ];
  document.getElementById("analyticsKpis").innerHTML = cards
    .map(([l, v]) => `<div class="kpi-card kpi-accent"><div class="kpi-label">${l}</div><div class="kpi-value">${v}</div></div>`)
    .join("");

  document.getElementById("expensesBody").innerHTML = (d.expenses || [])
    .map((e) => `<tr><td>${esc(e.category)}</td><td>${esc(e.description)}</td><td>₹${Number(e.amount).toFixed(2)}</td><td>${esc(e.expense_date)}</td></tr>`)
    .join("");
}

document.getElementById("expenseForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  await fetch("/api/admin/expenses", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      category: document.getElementById("expCategory").value,
      description: document.getElementById("expDesc").value,
      amount: document.getElementById("expAmount").value,
    }),
  });
  e.target.reset();
  loadAnalytics();
});

// Customers & Feedback
async function loadCustomers() {
  const [cRes, fRes] = await Promise.all([fetch("/api/admin/customers"), fetch("/api/admin/feedback")]);
  const cData = await cRes.json();
  const fData = await fRes.json();

  document.getElementById("customersBody").innerHTML = (cData.customers || [])
    .map(
      (c) => `<tr>
        <td><strong>${esc(c.name)}</strong></td>
        <td>${esc(c.email)}</td>
        <td>${esc(c.phone || "-")}</td>
        <td>${c.order_count}</td>
        <td>₹${Number(c.total_spent).toFixed(2)}</td>
        <td>${(c.frequent_products || []).map((fp) => `${esc(fp.name)} (${fp.qty})`).join(", ") || "-"}</td>
        <td><button class="btn btn-secondary btn-sm" onclick="openQuickPrint('customer_detail', '${c.id}')">🖨️</button></td>
      </tr>`
    )
    .join("");

  document.getElementById("feedbackBadges").innerHTML = (fData.summary || [])
    .map((s) => `<span class="badge badge-info" style="margin-left:6px;">${esc(s.category)}: ${s.count}</span>`)
    .join("");

  document.getElementById("feedbackBody").innerHTML = (fData.feedback || [])
    .map(
      (f) => `<tr><td>${esc(f.customer_name)}</td><td><span class="badge badge-info">${esc(f.category)}</span></td><td>${esc(f.ai_sentiment || "-")}</td><td>${esc(f.message)}</td><td>${esc(String(f.created_at).slice(0, 16))}</td></tr>`
    )
    .join("");
}

// Reports
async function exportReport(fmt) {
  const report_type = document.getElementById("reportTypeSelect").value;
  const box = document.getElementById("reportDownloadResult");
  if (box) box.innerHTML = `<div class="alert alert-success show">Generating ${fmt.toUpperCase()} report...</div>`;
  const res = await fetch("/api/admin/reports/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ report_type, export_format: fmt }),
  });
  const data = await res.json();
  if (!res.ok || !data.ok) {
    if (box) box.innerHTML = `<div class="alert alert-error show">${esc(data.error || "Report generation failed.")}</div>`;
    return;
  }
  box.innerHTML = `<div class="alert alert-success show">
    <strong>${esc(data.report_title)}</strong> ready (${data.row_count} records).
    <a class="btn btn-primary btn-sm" style="margin-left:10px;" href="${esc(data.download_url)}" download="${esc(data.filename)}">⬇ Download ${fmt.toUpperCase()}</a>
  </div>`;
  triggerDirectDownload(data.download_url, data.filename);
}

// ==================== AI PRINT CENTER & PRINTER INTEGRATION ====================
let qzTrayConnected = false;
let detectedOsPrinters = [];

function showPrintStatus(msg, isError = false) {
  const el = document.getElementById("printStatusAlert");
  if (!el) return;
  el.textContent = msg;
  el.className = `alert show ${isError ? "alert-error" : "alert-success"}`;
}

async function loadPrintCenter() {
  await connectPrinters();
  await refreshPrintPreview();
  await loadPrintHistory();
}

async function connectPrinters() {
  const res = await fetch("/api/admin/print/printers");
  if (!res.ok) return;
  const data = await res.json();
  detectedOsPrinters = data.os_printers || [];
  const settings = data.settings || {};

  document.getElementById("printerChannelSelect").value = settings.printer_channel || "browser_print";
  document.getElementById("printPaperSize").value = settings.paper_size || "A4";
  document.getElementById("printOrientation").value = settings.orientation || "portrait";
  document.getElementById("printCopies").value = settings.copies || 1;
  document.getElementById("printColorMode").value = settings.color_mode || "color";
  document.getElementById("printMargins").value = settings.margins_mm || 12;

  populatePrinterDropdown(settings.selected_printer);
}

function populatePrinterDropdown(savedName = "") {
  const sel = document.getElementById("selectedPrinterDropdown");
  const channel = document.getElementById("printerChannelSelect").value;
  const badge = document.getElementById("printerStatusBadge");
  const diag = document.getElementById("printerDiagnosticMsg");

  const opts = [];
  if (channel === "browser_print") {
    opts.push(`<option value="browser_native">Browser Print Dialog (window.print)</option>`);
    badge.className = "badge badge-info";
    badge.textContent = "Browser Print Ready";
    diag.textContent = "Uses your browser's native print dialog. Physical completion depends on your OS printer selection.";
  } else if (channel === "qz_tray") {
    if (qzTrayConnected) {
      opts.push(`<option value="QZ_Default_Thermal">QZ Tray Connected Printer</option>`);
      badge.className = "badge badge-ok";
      badge.textContent = "QZ Tray Connected";
      diag.textContent = "Connected to local QZ Tray WebSocket agent.";
    } else {
      opts.push(`<option value="">No QZ Tray connection detected</option>`);
      badge.className = "badge badge-danger";
      badge.textContent = "QZ Tray Disconnected";
      diag.textContent = "QZ Tray agent is not detected on localhost:8181/8182. Start QZ Tray or switch to Browser Print.";
    }
  } else {
    if (detectedOsPrinters.length) {
      detectedOsPrinters.forEach((p) => {
        opts.push(`<option value="${esc(p.name)}">${esc(p.name)} [${esc(p.connection_type)} — ${esc(p.status)}]</option>`);
      });
      badge.className = "badge badge-ok";
      badge.textContent = `${detectedOsPrinters.length} OS Printer(s) Found`;
      diag.textContent = "Detected via operating system print spooler.";
    } else {
      opts.push(`<option value="">No OS Printers Detected</option>`);
      badge.className = "badge badge-danger";
      badge.textContent = "No Printer Detected";
      diag.textContent = "No USB or network OS printers were detected. Use Browser Print fallback or connect a printer.";
    }
  }
  sel.innerHTML = opts.join("");
  if (savedName) sel.value = savedName;
}

function onPrinterChannelChange() {
  populatePrinterDropdown();
}

function connectQzTray() {
  const diag = document.getElementById("printerDiagnosticMsg");
  const badge = document.getElementById("printerStatusBadge");
  try {
    const ws = new WebSocket("ws://localhost:8182");
    const timer = setTimeout(() => {
      try { ws.close(); } catch (_) {}
      qzTrayConnected = false;
      badge.className = "badge badge-danger";
      badge.textContent = "QZ Tray Disconnected";
      diag.textContent = "QZ Tray not running on localhost:8182. Install/start QZ Tray or use Browser Print fallback.";
    }, 1800);
    ws.onopen = () => {
      clearTimeout(timer);
      qzTrayConnected = true;
      document.getElementById("printerChannelSelect").value = "qz_tray";
      populatePrinterDropdown();
      ws.close();
    };
    ws.onerror = () => {
      clearTimeout(timer);
      qzTrayConnected = false;
      badge.className = "badge badge-danger";
      badge.textContent = "QZ Tray Disconnected";
      diag.textContent = "QZ Tray local printing agent could not be reached. Please verify QZ Tray is running.";
    };
  } catch (err) {
    qzTrayConnected = false;
    diag.textContent = "QZ Tray WebSocket check blocked or unavailable.";
  }
}

function currentPrintSettingsPayload() {
  return {
    printer_channel: document.getElementById("printerChannelSelect").value,
    selected_printer: document.getElementById("selectedPrinterDropdown").value,
    paper_size: document.getElementById("printPaperSize").value,
    orientation: document.getElementById("printOrientation").value,
    copies: Number(document.getElementById("printCopies").value || 1),
    color_mode: document.getElementById("printColorMode").value,
    margins_mm: Number(document.getElementById("printMargins").value || 12),
  };
}

async function savePrintSettings() {
  const res = await fetch("/api/admin/print/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(currentPrintSettingsPayload()),
  });
  const d = await res.json();
  showPrintStatus(d.ok ? "Print settings saved." : (d.error || "Could not save settings."), !d.ok);
}

async function refreshPrintPreview() {
  const payload = {
    ...currentPrintSettingsPayload(),
    document_type: document.getElementById("printDocType").value,
    reference_id: document.getElementById("printRefId").value.trim(),
  };
  const res = await fetch("/api/admin/print/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  const pane = document.getElementById("printPreviewPane");
  if (!res.ok || !data.ok) {
    pane.innerHTML = `<div class="alert alert-error show">${esc(data.error || "Preview unavailable.")}</div>`;
    return;
  }
  pane.innerHTML = data.print_html;
}

function triggerBrowserPrint(html, copies = 1) {
  const host = document.getElementById("printCanvasHost");
  host.innerHTML = Array.from({ length: Math.max(1, Number(copies || 1)) }, () => `<div style="page-break-after:always;">${html}</div>`).join("");
  window.print();
}

async function executePrintJob(isTest = false) {
  const settings = currentPrintSettingsPayload();
  const payload = {
    ...settings,
    document_type: document.getElementById("printDocType").value,
    reference_id: document.getElementById("printRefId").value.trim(),
    qz_connected: qzTrayConnected,
    test_print: isTest,
  };
  const res = await fetch("/api/admin/print/execute", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok || !data.ok) {
    showPrintStatus(data.error || data.message || "Printer disconnected or unavailable.", true);
    loadPrintHistory();
    return;
  }
  showPrintStatus(`${data.status}: ${data.message}`, false);
  if (data.status === "browser_dialog_opened" && data.print_html) {
    triggerBrowserPrint(data.print_html, data.copies || settings.copies);
  }
  loadPrintHistory();
}

function runTestPrint() {
  executePrintJob(true);
}

async function downloadPrintPdf() {
  const payload = {
    document_type: document.getElementById("printDocType").value,
    reference_id: document.getElementById("printRefId").value.trim(),
  };
  const res = await fetch("/api/admin/print/download-pdf", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok || !data.ok) {
    return showPrintStatus(data.error || "PDF generation failed.", true);
  }
  showPrintStatus(`PDF ready: ${data.filename}`, false);
  triggerDirectDownload(data.download_url, data.filename);
}

async function loadPrintHistory() {
  const res = await fetch("/api/admin/print/history");
  if (!res.ok) return;
  const data = await res.json();
  document.getElementById("printHistoryBody").innerHTML = (data.history || [])
    .map(
      (h) => `<tr>
        <td><strong>${esc(h.document_name)}</strong></td>
        <td>${esc(h.document_type)}</td>
        <td>${esc(String(h.printed_at).slice(0, 19))}</td>
        <td>${h.copies}</td>
        <td>${esc(h.paper_size)} (${esc(h.orientation)})</td>
        <td>${esc(h.selected_printer)}</td>
        <td>${esc(h.requested_by_name)}</td>
        <td><span class="badge ${h.status.startsWith("submitted") ? "badge-ok" : h.status === "browser_dialog_opened" ? "badge-info" : "badge-danger"}">${esc(h.status)}</span></td>
      </tr>`
    )
    .join("");
}

function openQuickPrint(docType, refId = "") {
  const navBtn = Array.from(document.querySelectorAll(".sidebar .nav-item")).find((b) => (b.getAttribute("onclick") || "").includes("'print'"));
  showAdminSection("print", navBtn);
  document.getElementById("printDocType").value = docType;
  document.getElementById("printRefId").value = refId;
  refreshPrintPreview();
}

function printSelectedReport() {
  const rtype = document.getElementById("reportTypeSelect").value;
  const map = {
    daily_sales: "daily_sales_report",
    weekly_business: "monthly_business_report",
    monthly_turnover: "monthly_business_report",
    inventory: "inventory_sheet",
    orders: "order_detail",
    payments: "payment_receipt",
    customers: "customer_detail",
  };
  openQuickPrint(map[rtype] || "daily_sales_report", "");
}

// Agent Logs & Pending Admins
async function loadAgentLogs() {
  const [logRes, admRes] = await Promise.all([fetch("/api/admin/agent-logs"), fetch("/api/admin/pending-admins")]);
  const logData = await logRes.json();
  const admData = await admRes.json();

  const pAdmins = admData.pending_admins || [];
  const card = document.getElementById("pendingAdminsCard");
  if (pAdmins.length) {
    card.style.display = "block";
    document.getElementById("pendingAdminsList").innerHTML = pAdmins
      .map(
        (a) => `<div style="display:flex; justify-content:space-between; padding:8px 0; border-bottom:1px solid #e2e8f0;">
          <span><strong>${esc(a.username)}</strong> (${esc(a.email)})</span>
          <button class="btn btn-success btn-sm" onclick="approveAdmin(${a.id})">Approve Admin</button>
        </div>`
      )
      .join("");
  } else {
    card.style.display = "none";
  }

  document.getElementById("agentLogsBody").innerHTML = (logData.logs || [])
    .map(
      (l) => `<tr>
        <td>${esc(String(l.created_at).slice(0, 19))}</td>
        <td>${esc(l.actor_role)}</td>
        <td><strong>${esc(l.agent_name)}</strong></td>
        <td><code>${esc(l.tool_name)}</code></td>
        <td><span class="badge ${l.output_status === "success" ? "badge-ok" : l.output_status === "awaiting_confirmation" ? "badge-warn" : "badge-danger"}">${esc(l.output_status)}</span></td>
        <td>${l.requires_confirmation ? (l.confirmed_by_user ? "Confirmed" : "Pending") : "No"}</td>
        <td>${l.execution_ms} ms</td>
      </tr>`
    )
    .join("");
}

async function approveAdmin(id) {
  await fetch(`/api/admin/pending-admins/${id}/approve`, { method: "POST" });
  loadAgentLogs();
}

// Init
document.addEventListener("DOMContentLoaded", () => {
  applyLanguageStrings(document.getElementById("adminLanguage").value);
  loadOverview();
  loadNotifications();
});
