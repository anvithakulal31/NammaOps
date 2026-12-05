/* Customer Dashboard, AI Shopping Assistant, Map Discovery & Sandbox Payments */
let userLat = 12.9784;
let userLng = 77.6408;
let activeSandboxOrder = null;

function esc(val) {
  return String(val ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function showCustSection(name, btn) {
  document.querySelectorAll(".section-panel").forEach((s) => s.classList.remove("active"));
  document.getElementById(`csec-${name}`).classList.add("active");
  document.querySelectorAll(".sidebar .nav-item").forEach((n) => n.classList.remove("active"));
  const targetBtn = btn || Array.from(document.querySelectorAll(".sidebar .nav-item")).find((b) => (b.getAttribute("onclick") || "").includes(`'${name}'`));
  if (targetBtn) targetBtn.classList.add("active");
  document.getElementById("custSidebar").classList.remove("open");

  if (name === "assistant") loadCustChatHistory();
  if (name === "stocks") loadCustomerStocks();
  if (name === "search") searchProducts();
  if (name === "shops") loadNearbyShops();
  if (name === "orders") loadCustOrders();
  if (name === "payments") loadCustPayments();
  if (name === "feedback") loadCustFeedback();
  if (name === "profile") loadCustProfile();
}

async function logoutCust() {
  await fetch("/api/auth/logout", { method: "POST" });
  window.location.href = "/login";
}

function updateUserLocationPreset() {
  const [lat, lng] = document.getElementById("custLocationPreset").value.split(",").map(Number);
  userLat = lat;
  userLng = lng;
  loadCustomerStocks();
  searchProducts();
  loadNearbyShops();
}

async function changeCustLanguage(lang) {
  applyLanguageStrings(lang);
  await fetch("/api/assistant/language", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ language: lang }),
  });
}

async function loadCustNotifs() {
  const res = await fetch("/api/customer/notifications");
  if (!res.ok) return;
  const data = await res.json();
  const list = data.notifications || [];
  document.getElementById("custNotifBadge").textContent = list.filter((n) => !n.is_read).length;
  document.getElementById("custNotifList").innerHTML = list.map((n) => `<div style="padding:6px 0; border-bottom:1px solid #e2e8f0;"><strong>${esc(n.title)}</strong>: ${esc(n.message)}</div>`).join("") || "No notifications.";
}

function toggleCustNotifs() {
  const d = document.getElementById("custNotifDrawer");
  d.style.display = d.style.display === "none" ? "block" : "none";
}

function quickSearchFromTopbar() {
  const q = document.getElementById("topProductSearch").value.trim();
  document.getElementById("prodSearchInput").value = q;
  showCustSection("search");
}

// Live Available Stocks Catalog for Customer
async function loadCustomerStocks() {
  const q = document.getElementById("stockSearchFilter")?.value.trim() || "";
  const shopId = document.getElementById("stockShopFilter")?.value || "";
  const cat = document.getElementById("stockCategoryFilter")?.value || "";
  const inOnly = document.getElementById("stockInOnlyToggle")?.checked ? "true" : "false";

  const res = await fetch(
    `/api/customer/stocks?q=${encodeURIComponent(q)}&shop_id=${encodeURIComponent(shopId)}&category=${encodeURIComponent(cat)}&in_stock_only=${inOnly}&lat=${userLat}&lng=${userLng}`
  );
  if (!res.ok) return;
  const data = await res.json();
  const stocks = data.stocks || [];

  const shopSel = document.getElementById("stockShopFilter");
  if (shopSel && data.shops && shopSel.options.length <= 1) {
    shopSel.innerHTML = `<option value="">All Registered Shops</option>` + data.shops.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
    shopSel.value = shopId;
  }

  const inStockItems = stocks.filter((s) => s.available_quantity > 0);
  const totalUnits = stocks.reduce((acc, s) => acc + Number(s.available_quantity || 0), 0);
  const outItems = stocks.filter((s) => s.available_quantity === 0);

  document.getElementById("custStocksKpis").innerHTML = [
    ["Products Shown", stocks.length, "kpi-accent"],
    ["Available Items", inStockItems.length, "kpi-accent"],
    ["Total Units Ready", totalUnits, "kpi-accent"],
    ["Out of Stock", outItems.length, outItems.length > 0 ? "kpi-warn" : "kpi-accent"],
  ]
    .map(([l, v, c]) => `<div class="kpi-card ${c}"><div class="kpi-label">${l}</div><div class="kpi-value">${v}</div></div>`)
    .join("");

  document.getElementById("custStocksGrid").innerHTML = stocks.length
    ? stocks
        .map((p) => {
          const badgeCls = p.available_quantity === 0 ? "badge-danger" : p.stock_status === "low_stock" ? "badge-warn" : "badge-ok";
          const badgeTxt = p.available_quantity === 0 ? "Out of Stock" : p.stock_status === "low_stock" ? `Low Stock (${p.available_quantity} left)` : `In Stock (${p.available_quantity} ${esc(p.unit)})`;
          return `<div class="product-card">
            <div>
              <div style="display:flex; justify-content:space-between; gap:6px; align-items:center;">
                <span class="badge ${badgeCls}">${badgeTxt}</span>
                <span style="font-size:0.75rem; color:#94a3b8;">${esc(p.category)}</span>
              </div>
              <h3 style="margin-top:8px; font-size:1.05rem;">${esc(p.product_name)}</h3>
              <div style="font-size:0.84rem; color:#cbd5e1; margin-top:4px;">
                <strong>Shop:</strong> ${esc(p.shop_name)} (${p.distance_km} km)<br/>
                <strong>Address:</strong> ${esc(p.shop_address)}<br/>
                <strong>Hours:</strong> ${esc(p.opening_hours)} • ⭐ ${p.avg_rating}
              </div>
            </div>
            <div style="display:flex; justify-content:space-between; align-items:center; padding-top:8px; border-top:1px solid rgba(52,211,153,0.22);">
              <strong style="font-size:1.15rem; color:#34d399;">₹${p.price} <small style="font-size:0.72rem; color:#94a3b8;">/${esc(p.unit)}</small></strong>
              ${p.available_quantity > 0
                ? `<div style="display:flex; gap:6px;">
                     <button class="btn btn-secondary btn-sm" onclick="bookProductNow('${esc(p.product_name)}', '${esc(p.shop_name)}')">Reserve Pickup</button>
                     <button class="btn btn-primary btn-sm" onclick="orderProductNow(${p.product_id})">Order Now</button>
                   </div>`
                : `<span style="font-size:0.78rem; color:#fca5a5;">Currently Unavailable</span>`}
            </div>
          </div>`;
        })
        .join("")
    : `<div class="alert alert-error show">No stocks match your selected filter.</div>`;
}

// AI Shopping Assistant
async function loadCustChatHistory() {
  const res = await fetch("/api/assistant/history?session_id=cust_main");
  if (!res.ok) return;
  const data = await res.json();
  const box = document.getElementById("custChatMessages");
  if (!data.messages || !data.messages.length) {
    box.innerHTML = `<div class="chat-bubble chat-ai"><span class="agent-tag">ShopDiscoveryAgent</span>Hello! Ask me to find products near you, compare prices across registered shops, book pickups, or check your orders.</div>`;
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

function custSuggest(txt) {
  document.getElementById("custChatInput").value = txt;
  sendCustChat();
}

async function sendCustChat() {
  const inp = document.getElementById("custChatInput");
  const fileEl = document.getElementById("custAssistantFile");
  const msg = inp.value.trim();
  const file = fileEl.files[0];
  if (!msg && !file) return;

  const box = document.getElementById("custChatMessages");
  box.innerHTML += `<div class="chat-bubble chat-user">${esc(msg || file.name)}</div>`;
  inp.value = "";
  box.scrollTop = box.scrollHeight;

  const lang = document.getElementById("custLanguage").value;
  let res;
  if (file) {
    const fd = new FormData();
    fd.append("message", msg);
    fd.append("language", lang);
    fd.append("session_id", "cust_main");
    fd.append("lat", userLat);
    fd.append("lng", userLng);
    fd.append("file", file);
    res = await fetch("/api/assistant/chat", { method: "POST", body: fd });
    fileEl.value = "";
  } else {
    res = await fetch("/api/assistant/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: msg, language: lang, session_id: "cust_main", lat: userLat, lng: userLng }),
    });
  }
  const data = await res.json();
  box.innerHTML += `<div class="chat-bubble chat-ai"><span class="agent-tag">${esc(data.agent_used || "CustomerAssistant")}</span><br/>${esc(data.reply || data.error)}</div>`;
  box.scrollTop = box.scrollHeight;

  if (document.getElementById("custVoiceReply").checked && data.reply && "speechSynthesis" in window) {
    const u = new SpeechSynthesisUtterance(data.reply.slice(0, 300));
    u.lang = (window.OPS_I18N[lang] || window.OPS_I18N.en).bcp47;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(u);
  }
}

function startCustVoice() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return alert("Browser speech recognition unavailable.");
  const lang = document.getElementById("custLanguage").value;
  const rec = new SR();
  rec.lang = (window.OPS_I18N[lang] || window.OPS_I18N.en).bcp47;
  rec.onresult = (ev) => {
    document.getElementById("custChatInput").value = ev.results[0][0].transcript;
    sendCustChat();
  };
  rec.start();
}

// Product Search
async function searchProducts() {
  const q = document.getElementById("prodSearchInput").value.trim();
  const minQty = document.getElementById("prodMinQty").value || 1;
  const res = await fetch(`/api/customer/search-products?q=${encodeURIComponent(q)}&min_qty=${minQty}&lat=${userLat}&lng=${userLng}`);
  const data = await res.json();

  const nearest = data.nearest_available_shop;
  document.getElementById("nearestHighlight").innerHTML = nearest
    ? `<div class="alert alert-success show"><strong>Nearest Available Shop:</strong> ${esc(nearest.shop_name)} (${nearest.distance_km} km away) — <strong>${esc(nearest.product_name)}</strong> at ₹${nearest.price} (${nearest.available_quantity} in stock) | ${esc(nearest.shop_address)}</div>`
    : `<div class="alert alert-error show">No exact stock match found for "${esc(q)}". Showing alternative products from nearby registered shops below.</div>`;

  const list = (data.results && data.results.length) ? data.results : (data.alternatives || []);
  document.getElementById("productSearchResults").innerHTML = list
    .map(
      (p) => `<div class="product-card">
        <div>
          <span class="badge badge-ok">Verified Inventory</span>
          <h3 style="margin-top:8px; font-size:1.05rem;">${esc(p.product_name)}</h3>
          <div style="font-size:0.84rem; color:#cbd5e1; margin-top:4px;">
            <strong>Shop:</strong> ${esc(p.shop_name)} (${p.distance_km} km)<br/>
            <strong>Address:</strong> ${esc(p.shop_address || p.address)}<br/>
            <strong>Available Qty:</strong> ${p.available_quantity} • <strong>Rating:</strong> ⭐ ${p.product_rating || 4.5}
          </div>
        </div>
        <div style="display:flex; justify-content:space-between; align-items:center; padding-top:8px; border-top:1px solid rgba(52,211,153,0.22);">
          <strong style="font-size:1.15rem; color:#34d399;">₹${p.price || p.selling_price}</strong>
          <div style="display:flex; gap:6px;">
            <button class="btn btn-secondary btn-sm" onclick="bookProductNow('${esc(p.product_name)}', '${esc(p.shop_name)}')">Reserve Pickup</button>
            <button class="btn btn-primary btn-sm" onclick="orderProductNow(${p.product_id})">Order Now</button>
          </div>
        </div>
      </div>`
    )
    .join("");
}

async function bookProductNow(productName, shopName) {
  const qty = parseInt(prompt(`How many units of "${productName}" would you like to reserve at ${shopName}?`, "2"), 10);
  if (!qty || qty <= 0) return;
  const res = await fetch("/api/customer/bookings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ product_name: productName, shop_name: shopName, quantity: qty, lat: userLat, lng: userLng }),
  });
  const d = await res.json();
  alert(d.ok ? `Reserved! Booking Code: ${d.booking_code} (Total ₹${d.total_price})` : d.error);
  searchProducts();
}

async function orderProductNow(productId) {
  const qty = parseInt(prompt("Enter order quantity:", "1"), 10);
  if (!qty || qty <= 0) return;
  const res = await fetch("/api/customer/orders", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ product_id: productId, quantity: qty }),
  });
  const d = await res.json();
  if (!res.ok || !d.ok) return alert(d.error || "Order failed.");
  alert(`Order ${d.order_number} placed (Total ₹${d.total_amount}). Opening Payment Sandbox.`);
  showCustSection("orders");
}

// Nearby Shops & Map
async function loadNearbyShops() {
  const cat = document.getElementById("shopCategoryFilter").value;
  const res = await fetch(`/api/customer/nearby-shops?category=${encodeURIComponent(cat)}&lat=${userLat}&lng=${userLng}`);
  const data = await res.json();

  document.getElementById("mapModeBadge").textContent = data.google_maps_enabled ? "Google Maps API Live" : "Demo Map Mode (Interactive)";
  renderShopsMap(data.registered_shops || [], data.external_map_listings || []);

  document.getElementById("registeredShopsList").innerHTML = (data.registered_shops || [])
    .map(
      (s) => `<div style="padding:12px; border:1px solid rgba(52,211,153,0.3); border-radius:10px; margin-bottom:10px; background:rgba(15,30,24,0.78);">
        <div style="display:flex; justify-content:space-between;">
          <strong>${esc(s.name)}</strong>
          <span class="badge badge-ok">${s.distance_km} km • ⭐ ${s.avg_rating}</span>
        </div>
        <div style="font-size:0.82rem; color:#cbd5e1; margin:4px 0;">${esc(s.address)} • ${esc(s.opening_hours)}</div>
        <div style="font-size:0.8rem; margin-top:6px;">
          <strong>Live Inventory:</strong> ${(s.available_products || []).map((p) => `${esc(p.name)} (${p.available_quantity} @ ₹${p.selling_price})`).join(", ")}
        </div>
        <a class="btn btn-secondary btn-sm" style="margin-top:8px;" target="_blank" href="https://www.google.com/maps/dir/?api=1&destination=${s.latitude},${s.longitude}">Get Directions</a>
      </div>`
    )
    .join("");

  document.getElementById("externalShopsList").innerHTML = (data.external_map_listings || [])
    .map(
      (e) => `<div style="padding:12px; border:1px dashed #cbd5e1; border-radius:10px; margin-bottom:10px;">
        <div style="display:flex; justify-content:space-between;">
          <strong>${esc(e.name)}</strong>
          <span class="badge badge-warn">External Listing</span>
        </div>
        <div style="font-size:0.82rem; color:#64748b; margin-top:4px;">${esc(e.address)} • ${e.distance_km} km • ${esc(e.inventory_source)}</div>
      </div>`
    )
    .join("");
}

function renderShopsMap(regShops, extShops) {
  const container = document.getElementById("shopsMapContainer");
  if (window.GOOGLE_MAPS_KEY && window.google && window.google.maps) {
    const map = new google.maps.Map(container, { center: { lat: userLat, lng: userLng }, zoom: 13 });
    new google.maps.Marker({ position: { lat: userLat, lng: userLng }, map, title: "Your Location" });
    regShops.forEach((s) => {
      new google.maps.Marker({ position: { lat: s.latitude, lng: s.longitude }, map, title: `${s.name} (Verified Inventory)` });
    });
    return;
  }

  // Interactive Demo Map Canvas (clearly labelled Demo Mode)
  const allPts = [
    { name: "You", lat: userLat, lng: userLng, color: "#0a192f", tag: "Your Location" },
    ...regShops.map((s) => ({ name: s.name, lat: s.latitude, lng: s.longitude, color: "#2563eb", tag: `Verified (${s.distance_km} km)` })),
    ...extShops.map((e) => ({ name: e.name, lat: e.latitude, lng: e.longitude, color: "#f59e0b", tag: "External Listing" })),
  ];
  const minLat = Math.min(...allPts.map((p) => p.lat)) - 0.015;
  const maxLat = Math.max(...allPts.map((p) => p.lat)) + 0.015;
  const minLng = Math.min(...allPts.map((p) => p.lng)) - 0.015;
  const maxLng = Math.max(...allPts.map((p) => p.lng)) + 0.015;

  container.innerHTML = `<div style="padding:10px 14px; font-size:0.78rem; color:#1e3a8a; font-weight:700;">Demo Map Mode (Google Maps API key not set — showing relative coordinates)</div>` +
    allPts
      .map((p) => {
        const left = 10 + ((p.lng - minLng) / Math.max(0.001, maxLng - minLng)) * 78;
        const top = 16 + ((maxLat - p.lat) / Math.max(0.001, maxLat - minLat)) * 68;
        return `<div style="position:absolute; left:${left.toFixed(1)}%; top:${top.toFixed(1)}%; transform:translate(-50%,-50%); background:${p.color}; color:#fff; padding:5px 9px; border-radius:999px; font-size:0.74rem; box-shadow:0 4px 10px rgba(0,0,0,0.2); white-space:nowrap;">
          📍 ${esc(p.name)} <small style="opacity:0.85;">(${esc(p.tag)})</small>
        </div>`;
      })
      .join("");
}

// Bookings & Orders
async function loadCustOrders() {
  const res = await fetch("/api/customer/bookings");
  const data = await res.json();
  document.getElementById("custBookingsBody").innerHTML = (data.bookings || [])
    .map(
      (b) => `<tr>
        <td><strong>${esc(b.booking_code)}</strong></td>
        <td>${esc(b.product_name)}</td>
        <td>${esc(b.shop_name)}</td>
        <td>${b.quantity}</td>
        <td>₹${Number(b.total_price).toFixed(2)}</td>
        <td><span class="badge badge-info">${esc(b.status)}</span></td>
        <td>${esc(String(b.pickup_date || "").slice(0, 16))}</td>
        <td>${b.status === "reserved" ? `<button class="btn btn-danger btn-sm" onclick="cancelCustBooking('${esc(b.booking_code)}')">Cancel</button>` : "-"}</td>
      </tr>`
    )
    .join("");

  document.getElementById("custOrdersBody").innerHTML = (data.orders || [])
    .map(
      (o) => `<tr>
        <td><strong>${esc(o.order_number)}</strong></td>
        <td>${esc(o.shop_name)}</td>
        <td><span class="badge badge-info">${esc(o.status)}</span></td>
        <td>₹${Number(o.total_amount).toFixed(2)}</td>
        <td>${esc(String(o.order_date).slice(0, 16))}</td>
        <td><button class="btn btn-primary btn-sm" onclick="openSandboxCheckout(${o.id})">Pay Sandbox</button></td>
      </tr>`
    )
    .join("");
}

async function cancelCustBooking(code) {
  const res = await fetch(`/api/customer/bookings/${encodeURIComponent(code)}/cancel`, { method: "POST" });
  const d = await res.json();
  alert(d.ok ? "Booking cancelled and stock released." : d.error);
  loadCustOrders();
}

// Sandbox Payments
async function openSandboxCheckout(orderId) {
  const res = await fetch("/api/customer/payments/create-sandbox-order", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ order_id: orderId }),
  });
  const d = await res.json();
  if (!d.ok) return alert(d.error);
  activeSandboxOrder = { order_id: orderId, gateway_order_id: d.sandbox.gateway_order_id, amount: d.sandbox.amount_inr, order_number: d.order_number };
  showCustSection("payments");
  document.getElementById("sandboxCheckoutCard").style.display = "block";
  document.getElementById("sandboxCheckoutInfo").innerHTML = `Order <strong>${esc(d.order_number)}</strong> — Amount: <strong>₹${d.sandbox.amount_inr}</strong> (${esc(d.sandbox.note || "Sandbox Mode")})`;
}

async function completeSandboxPayment(outcome) {
  if (!activeSandboxOrder) return;
  const method = document.getElementById("sandboxMethod").value;
  const res = await fetch("/api/customer/payments/verify-sandbox", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      order_id: activeSandboxOrder.order_id,
      gateway_order_id: activeSandboxOrder.gateway_order_id,
      payment_method: method,
      simulate_outcome: outcome,
    }),
  });
  const d = await res.json();
  alert(d.ok ? `Digital Receipt: ${d.receipt.transaction_ref} — Payment ${d.receipt.status.toUpperCase()} (₹${d.amount})` : `Payment failed (${d.receipt?.transaction_ref || "error"})`);
  document.getElementById("sandboxCheckoutCard").style.display = "none";
  loadCustPayments();
}

async function loadCustPayments() {
  const res = await fetch("/api/customer/payments");
  const data = await res.json();
  document.getElementById("custPaymentsBody").innerHTML = (data.payments || [])
    .map(
      (p) => `<tr><td><code>${esc(p.transaction_ref)}</code></td><td>${esc(p.order_number)}</td><td>₹${Number(p.amount).toFixed(2)}</td><td>${esc(p.payment_method)}</td><td><span class="badge ${p.payment_status === "paid" ? "badge-ok" : "badge-warn"}">${esc(p.payment_status)}</span></td><td>${esc(String(p.payment_date || "-").slice(0, 16))}</td></tr>`
    )
    .join("");
}

// Feedback & Ratings
async function loadCustFeedback() {
  const res = await fetch("/api/customer/feedback");
  const data = await res.json();
  document.getElementById("myFeedbackList").innerHTML = (data.feedback || [])
    .map((f) => `<div style="padding:8px 0; border-bottom:1px solid #e2e8f0;"><span class="badge badge-info">${esc(f.category)}</span> ${esc(f.message)} <small style="color:#64748b;">(${esc(String(f.created_at).slice(0, 16))})</small></div>`)
    .join("") || "No feedback submitted yet.";
}

document.getElementById("feedbackForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const res = await fetch("/api/customer/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message: document.getElementById("fbMessage").value }),
  });
  const d = await res.json();
  alert(d.ok ? `Feedback submitted (AI categorized as: ${d.categorized_as})` : d.error);
  e.target.reset();
  loadCustFeedback();
});

document.getElementById("ratingForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const res = await fetch("/api/customer/ratings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      shop_id: Number(document.getElementById("rateShopId").value),
      rating_value: Number(document.getElementById("rateValue").value),
      review_text: document.getElementById("rateReview").value,
    }),
  });
  const d = await res.json();
  alert(d.ok ? "Rating saved!" : d.error);
  e.target.reset();
});

// Profile
async function loadCustProfile() {
  const res = await fetch("/api/customer/profile");
  const d = await res.json();
  if (d.profile) {
    document.getElementById("profName").value = d.profile.name || "";
    document.getElementById("profPhone").value = d.profile.phone || "";
    document.getElementById("profAddress").value = d.profile.address || "";
  }
}

document.getElementById("profileForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  await fetch("/api/customer/profile", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: document.getElementById("profName").value,
      phone: document.getElementById("profPhone").value,
      address: document.getElementById("profAddress").value,
      latitude: userLat,
      longitude: userLng,
    }),
  });
  alert("Profile saved!");
});

document.addEventListener("DOMContentLoaded", () => {
  applyLanguageStrings(document.getElementById("custLanguage").value);
  loadCustChatHistory();
  loadCustNotifs();
});
