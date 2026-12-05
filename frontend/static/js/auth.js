/* Authentication, User/Admin Registration & Admin OTP Password Recovery */
let resetToken = "";

function showAuthAlert(msg, isError = true) {
  const el = document.getElementById("authAlert");
  el.textContent = msg;
  el.className = `alert show ${isError ? "alert-error" : "alert-success"}`;
}

function clearAuthAlert() {
  const el = document.getElementById("authAlert");
  el.className = "alert";
  el.textContent = "";
}

async function safeApiPost(url, payload) {
  if (window.location.protocol === "file:") {
    return {
      ok: false,
      error: "You opened login.html directly as a file. Start Flask (`python app.py`) and open http://127.0.0.1:5000",
    };
  }
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const text = await res.text();
    let data = {};
    try {
      data = JSON.parse(text);
    } catch (_) {
      return { ok: false, error: `Server returned HTTP ${res.status} (non-JSON response). Check Flask terminal logs.` };
    }
    if (!res.ok && !data.error) {
      data.error = `Request failed with HTTP ${res.status}.`;
    }
    return data;
  } catch (err) {
    return {
      ok: false,
      error: "Cannot connect to Flask backend at http://127.0.0.1:5000. Make sure `python app.py` is running.",
    };
  }
}

function showAuthView(view) {
  clearAuthAlert();
  let target = view;
  if (view === "register-user" || view === "register-admin") {
    target = "register";
    const sel = document.getElementById("regAccountType");
    if (sel) sel.value = view === "register-admin" ? "admin" : "user";
    toggleRegisterRoleFields();
  }
  ["login", "register", "forgot"].forEach((v) => {
    const node = document.getElementById(`view-${v}`);
    if (node) node.style.display = v === target ? "block" : "none";
  });
  if (target === "forgot") {
    document.getElementById("otpStep1").style.display = "block";
    document.getElementById("otpStep2").style.display = "none";
    document.getElementById("otpStep3").style.display = "none";
  }
}

function toggleRegisterRoleFields() {
  const accType = document.getElementById("regAccountType")?.value || "user";
  const box = document.getElementById("adminExtraFields");
  if (box) box.style.display = accType === "admin" ? "block" : "none";
}

async function sendAdminRegOtp() {
  clearAuthAlert();
  const username = document.getElementById("regUsername").value.trim();
  const email = document.getElementById("regEmail").value.trim();

  const data = await safeApiPost("/api/auth/register-admin/send-otp", {
    username,
    email,
  });
  if (!data.ok) return showAuthAlert(data.error || "Could not send Admin Registration OTP.");
  showAuthAlert(data.message, false);
}

function fillDemo(identifier, pw) {
  document.getElementById("loginIdentifier").value = identifier;
  document.getElementById("loginPassword").value = pw;
}

document.getElementById("loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  clearAuthAlert();
  const identifier = document.getElementById("loginIdentifier").value.trim();
  const password = document.getElementById("loginPassword").value;
  const data = await safeApiPost("/api/auth/login", { identifier, password });
  if (!data.ok) {
    return showAuthAlert(data.error || "Login failed.");
  }
  window.location.href = data.redirect;
});

document.getElementById("registerUnifiedForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  clearAuthAlert();
  const accountType = document.getElementById("regAccountType").value;
  const username = document.getElementById("regUsername").value.trim();
  const email = document.getElementById("regEmail").value.trim();
  const password = document.getElementById("regPassword").value;
  const confirm_password = document.getElementById("regConfirmPassword").value;

  if (password !== confirm_password) {
    return showAuthAlert("Password and Confirm Password must match.");
  }

  if (accountType === "admin") {
    const business_name = document.getElementById("admBusinessName")?.value.trim() || "";
    const business_address = document.getElementById("admBusinessAddress")?.value.trim() || "";
    const business_phone = document.getElementById("admBusinessPhone")?.value.trim() || "";
    const otp = document.getElementById("admRegOtp")?.value.trim() || "";

    if (!otp) {
      return showAuthAlert("Please click 'Send Admin OTP' and enter the 6-digit OTP first.");
    }

    const data = await safeApiPost("/api/auth/register-admin", {
      username,
      email,
      business_name,
      business_address,
      business_phone,
      otp,
      password,
      confirm_password,
    });
    if (!data.ok) return showAuthAlert(data.error || "Admin registration failed.");
    showAuthView("login");
    showAuthAlert(data.message, false);
    return;
  }

  const data = await safeApiPost("/api/auth/register-user", { username, email, password, confirm_password });
  if (!data.ok) return showAuthAlert(data.error || "Registration failed.");
  showAuthView("login");
  showAuthAlert(data.message, false);
});

async function sendAdminOtp() {
  clearAuthAlert();
  const email = document.getElementById("forgotEmail").value.trim();
  const data = await safeApiPost("/api/auth/admin/forgot-password/send-otp", { email });
  if (!data.ok) return showAuthAlert(data.error || "Could not send OTP.");
  showAuthAlert(data.message, false);
  document.getElementById("otpStep2").style.display = "block";
}

async function verifyAdminOtp() {
  clearAuthAlert();
  const email = document.getElementById("forgotEmail").value.trim();
  const otp = document.getElementById("forgotOtp").value.trim();
  const data = await safeApiPost("/api/auth/admin/forgot-password/verify-otp", { email, otp });
  if (!data.ok) return showAuthAlert(data.error || "OTP verification failed.");
  resetToken = data.reset_token;
  showAuthAlert(data.message, false);
  document.getElementById("otpStep3").style.display = "block";
}

async function resetAdminPassword() {
  clearAuthAlert();
  const email = document.getElementById("forgotEmail").value.trim();
  const new_password = document.getElementById("newAdminPw").value;
  const confirm_password = document.getElementById("confirmNewAdminPw").value;
  if (new_password !== confirm_password) return showAuthAlert("New passwords do not match.");
  const data = await safeApiPost("/api/auth/admin/forgot-password/reset", {
    email,
    reset_token: resetToken,
    new_password,
    confirm_password,
  });
  if (!data.ok) return showAuthAlert(data.error || "Password reset failed.");
  showAuthView("login");
  showAuthAlert(data.message, false);
}

document.addEventListener("DOMContentLoaded", async () => {
  if (window.location.protocol === "file:") {
    showAuthAlert("Opened via file:// — please run `python app.py` and visit http://127.0.0.1:5000");
    return;
  }
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    if (!res.ok || !data.ok) {
      showAuthAlert(
        `Database not ready (${data.database || "connection failed"}). Configure .env and run: python database/init_db.py`
      );
    }
  } catch (_) {
    showAuthAlert("Cannot reach backend health check. Make sure `python app.py` is running.");
  }
});
