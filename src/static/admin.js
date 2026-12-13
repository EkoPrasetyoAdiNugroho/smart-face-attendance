const adminLogin = document.getElementById("adminLogin");
const adminApp = document.getElementById("adminApp");
const loginForm = document.getElementById("adminLoginForm");
const loginMessage = document.getElementById("loginMessage");
const employeeForm = document.getElementById("employeeForm");
const settingsForm = document.getElementById("settingsForm");
const employeeMessage = document.getElementById("employeeMessage");
const settingsMessage = document.getElementById("settingsMessage");
const notice = document.getElementById("adminNotice");
const employeePhoto = document.getElementById("employeePhoto");
const preview = document.getElementById("photoPreview");
const previewName = document.getElementById("photoPreviewName");
const capturePanel = document.getElementById("capturePanel");
const captureVideo = document.getElementById("captureVideo");

let employeeRows = [];
let currentSettings = {};
let captureStream = null;
let previewUrl = "";

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function setFeedback(element, message, kind = "") {
  element.textContent = message;
  element.classList.toggle("is-error", kind === "error");
  element.classList.toggle("is-success", kind === "success");
}

function setNotice(message, kind = "") {
  notice.textContent = message;
  notice.className = `admin-notice${kind ? ` is-${kind}` : ""}`;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    cache: "no-store",
    ...options,
  });
  const payload = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== "/api/admin/login") {
    showLogin("Sesi admin berakhir. Silakan masuk kembali.");
  }
  if (!response.ok) {
    throw new Error(payload.detail || "Permintaan gagal. Periksa koneksi lalu coba lagi.");
  }
  return payload;
}

function showLogin(message = "") {
  adminApp.classList.add("hidden");
  adminLogin.classList.remove("hidden");
  setFeedback(loginMessage, message);
}

function showAdmin() {
  adminLogin.classList.add("hidden");
  adminApp.classList.remove("hidden");
}

function switchView(viewName) {
  document.querySelectorAll(".admin-view").forEach((view) => {
    view.classList.toggle("hidden", view.id !== `view-${viewName}`);
  });
  document.querySelectorAll(".admin-nav-button").forEach((button) => {
    const active = button.dataset.view === viewName;
    button.classList.toggle("is-current", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
}

function appendCell(row, value, className = "") {
  const cell = node("td", className, value || "—");
  row.append(cell);
  return cell;
}

function renderLogs(logs) {
  const body = document.getElementById("logsTable");
  body.replaceChildren();
  if (!logs.length) {
    const row = node("tr");
    const cell = node("td", "table-empty", "Belum ada riwayat absensi.");
    cell.colSpan = 5;
    row.append(cell);
    body.append(row);
    return;
  }
  logs.forEach((entry) => {
    const row = node("tr");
    appendCell(row, entry.time || entry.timestamp || "—");
    const nameCell = appendCell(row, entry.name || "—");
    const id = node("span", "table-subtext", entry.employee_id || "—");
    nameCell.append(id);
    appendCell(row, entry.department || "Umum");
    const statusCell = node("td");
    statusCell.append(node("span", "status-pill is-present", entry.status || "Hadir"));
    row.append(statusCell);
    appendCell(row, entry.provider || entry.sheets_mode || "Lokal");
    body.append(row);
  });
}

function renderRoster(roster, settings) {
  const box = document.getElementById("sheetRosterBox");
  const sheetLink = document.getElementById("sheetLink");
  box.replaceChildren();
  if (!roster || !roster.ok) {
    box.textContent = roster?.error || "Roster Google Sheet belum tersedia.";
    sheetLink.classList.add("hidden");
    document.getElementById("syncStatus").textContent = settings.has_sheets_webhook ? "Webhook terpasang" : "Lokal";
    return;
  }

  const sheetId = roster.sheet_id || settings.google_sheet_id;
  const gid = roster.sheet_gid || settings.sheet_gid || "0";
  if (sheetId) {
    sheetLink.href = `https://docs.google.com/spreadsheets/d/${encodeURIComponent(sheetId)}/edit?gid=${encodeURIComponent(gid)}#gid=${encodeURIComponent(gid)}`;
    sheetLink.classList.remove("hidden");
  }
  document.getElementById("rosterDate").textContent = `${roster.tab_name || "Daftar Hadir"} · ${roster.today_date || "Hari ini"}`;
  document.getElementById("syncStatus").textContent = "Google Sheet";

  const list = node("div", "roster-items");
  (roster.employees || []).forEach((employee) => {
    const item = node("span", "roster-person");
    item.append(node("span", "", employee.name || "Karyawan"));
    const present = (employee.today_status || "").toLowerCase().startsWith("hadir");
    item.append(node("span", `status-label${present ? " is-present" : ""}`, employee.today_status || "Belum Isi"));
    list.append(item);
  });
  box.append(list.children.length ? list : node("span", "", "Belum ada data kehadiran."));
}

function renderEmployeeRows(employees) {
  employeeRows = employees;
  document.getElementById("employeeCount").textContent = String(employees.length);
  document.getElementById("totalEmployees").textContent = String(employees.length);
  document.getElementById("presentEmployees").textContent = String(employees.filter((item) => item.status === "Hadir").length);

  const table = document.getElementById("employeesTable");
  const mobile = document.getElementById("employeesMobile");
  table.replaceChildren();
  mobile.replaceChildren();
  if (!employees.length) {
    const row = node("tr");
    const cell = node("td", "table-empty", "Belum ada karyawan terdaftar.");
    cell.colSpan = 5;
    row.append(cell);
    table.append(row);
    mobile.append(node("p", "table-empty", "Belum ada karyawan terdaftar."));
    return;
  }

  employees.forEach((employee) => {
    const row = node("tr");
    const nameCell = appendCell(row, employee.name || "—");
    nameCell.append(node("span", "table-subtext", employee.employee_id || "—"));
    appendCell(row, employee.employee_id || "—");
    appendCell(row, employee.department || "Umum");
    const statusCell = node("td");
    const present = employee.status === "Hadir";
    statusCell.append(node("span", `status-pill${present ? " is-present" : ""}`, employee.status || "Belum Hadir"));
    row.append(statusCell);
    const actionCell = node("td");
    const remove = node("button", "text-button", "Hapus");
    remove.type = "button";
    remove.dataset.deleteEmployee = employee.employee_id || "";
    remove.setAttribute("aria-label", `Hapus karyawan ${employee.name || employee.employee_id}`);
    actionCell.append(remove);
    row.append(actionCell);
    table.append(row);

    const card = node("article", "employee-mobile-row");
    card.append(node("strong", "", employee.name || "—"));
    const meta = node("span", "", `${employee.employee_id || "—"} · ${employee.department || "Umum"} · ${employee.status || "Belum Hadir"}`);
    card.append(meta);
    const mobileRemove = node("button", "text-button", "Hapus");
    mobileRemove.type = "button";
    mobileRemove.dataset.deleteEmployee = employee.employee_id || "";
    mobileRemove.setAttribute("aria-label", `Hapus karyawan ${employee.name || employee.employee_id}`);
    card.append(mobileRemove);
    mobile.append(card);
  });
}

function populateSettings(settings) {
  currentSettings = settings;
  document.getElementById("cfgRecognitionMode").value = settings.recognition_mode || "hybrid_apilogy";
  document.getElementById("cfgThreshold").value = settings.similarity_threshold ?? 70;
  document.getElementById("cfgCosineThreshold").value = settings.face_cosine_threshold ?? 0.45;
  document.getElementById("cfgCooldown").value = settings.cooldown_seconds ?? 60;
  document.getElementById("cfgConfirmFrames").value = settings.confirm_frames ?? 2;
  document.getElementById("cfgLiveness").checked = settings.enable_liveness ?? true;
  document.getElementById("cfgFallback").checked = settings.allow_local_fallback ?? false;
  document.getElementById("cfgApilogyUrl").value = settings.apilogy_base_url || "";
  document.getElementById("cfgSheetsMode").value = settings.sheets_mode || "auto";
  document.getElementById("cfgSummaryTab").value = settings.summary_tab_name || "IT Support";
  document.getElementById("cfgLogTab").value = settings.log_tab_name || "Log Absensi";
  document.getElementById("cfgSheetId").value = settings.google_sheet_id || "";
  document.getElementById("cfgSheetGid").value = settings.sheet_gid || "0";
  document.getElementById("cfgServiceAccount").value = settings.google_service_account_json || "";
  document.getElementById("cfgApilogyKey").value = "";
  document.getElementById("cfgWebhookUrl").value = "";
  document.getElementById("cfgWebhookToken").value = "";
  document.getElementById("cfgApilogyKey").placeholder = settings.has_apilogy_key ? "Tersimpan — isi hanya untuk mengganti" : "Masukkan API key";
  document.getElementById("cfgWebhookUrl").placeholder = settings.has_sheets_webhook ? `Tersimpan (${settings.sheets_webhook_host || "URL tersembunyi"}) — isi untuk mengganti` : "https://script.google.com/macros/s/.../exec";
  document.getElementById("cfgWebhookToken").placeholder = settings.has_sheets_webhook_token ? "Tersimpan — isi hanya untuk mengganti" : "Token bersama dari Script Property WEBHOOK_TOKEN";
  document.getElementById("webhookStatus").textContent = settings.has_sheets_webhook ? `Webhook tersimpan: ${settings.sheets_webhook_host || "host tersembunyi"}. Isi URL baru untuk mengganti.` : "Belum ada webhook tersimpan.";
  document.getElementById("webhookTokenStatus").textContent = settings.has_sheets_webhook_token ? "Token tersimpan. Isi token baru untuk mengganti; kosongkan untuk mempertahankan." : "Atur juga Script Property WEBHOOK_TOKEN di Apps Script.";
}

async function loadAdminData() {
  setNotice("Memuat data admin...");
  const [employees, logs, settings, roster] = await Promise.all([
    api("/api/employees"),
    api("/api/logs"),
    api("/api/settings"),
    api("/api/sheet-roster").catch((error) => ({ ok: false, error: error.message })),
  ]);
  renderEmployeeRows(employees.employees || []);
  renderLogs(logs.logs || []);
  populateSettings(settings);
  renderRoster(roster, settings);
  document.getElementById("adminDate").textContent = new Intl.DateTimeFormat("id-ID", {
    timeZone: "Asia/Makassar",
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(new Date());
  setNotice("");
}

async function boot() {
  try {
    const session = await api("/api/admin/session");
    if (!session.configured) {
      showLogin("Akses admin belum aktif. Pengelola harus mengatur ADMIN_PASSWORD di environment server.");
      return;
    }
    if (!session.authenticated) {
      showLogin();
      return;
    }
    showAdmin();
    await loadAdminData();
  } catch (error) {
    showLogin(error.message);
  }
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = document.getElementById("adminLoginButton");
  button.disabled = true;
  setFeedback(loginMessage, "Memeriksa password...");
  try {
    const password = document.getElementById("adminPassword").value;
    await api("/api/admin/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password }),
    });
    document.getElementById("adminPassword").value = "";
    showAdmin();
    await loadAdminData();
  } catch (error) {
    setFeedback(loginMessage, error.message, "error");
  } finally {
    button.disabled = false;
  }
});

document.getElementById("logoutButton").addEventListener("click", async () => {
  try {
    await api("/api/admin/logout", { method: "POST" });
    showLogin("Anda sudah keluar.");
  } catch (error) {
    setNotice(error.message, "error");
  }
});

document.querySelector(".admin-nav").addEventListener("click", (event) => {
  const button = event.target.closest("[data-view]");
  if (button) switchView(button.dataset.view);
});

document.querySelector(".admin-content").addEventListener("click", (event) => {
  const button = event.target.closest("[data-open-view]");
  if (button) switchView(button.dataset.openView);
});

document.getElementById("employeesTable").addEventListener("click", handleDeleteClick);
document.getElementById("employeesMobile").addEventListener("click", handleDeleteClick);

async function handleDeleteClick(event) {
  const button = event.target.closest("[data-delete-employee]");
  if (!button) return;
  const employeeId = button.dataset.deleteEmployee;
  const employee = employeeRows.find((item) => item.employee_id === employeeId);
  if (!employeeId || !window.confirm(`Hapus data ${employee?.name || employeeId}? Tindakan ini tidak dapat dibatalkan.`)) return;
  button.disabled = true;
  try {
    await api(`/api/employees/${encodeURIComponent(employeeId)}`, { method: "DELETE" });
    await loadAdminData();
    setNotice("Data karyawan berhasil dihapus.", "success");
  } catch (error) {
    setNotice(error.message, "error");
    button.disabled = false;
  }
}

function setPhotoFile(file) {
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = URL.createObjectURL(file);
  let previewImage = document.getElementById("photoPreviewImage");
  if (!previewImage) {
    previewImage = node("img");
    previewImage.id = "photoPreviewImage";
    previewImage.alt = "Pratinjau foto karyawan";
    preview.prepend(previewImage);
  }
  previewImage.src = previewUrl;
  previewName.textContent = file.name;
  preview.classList.remove("hidden");
}

function clearPhoto() {
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = "";
  document.getElementById("photoPreviewImage")?.remove();
  previewName.textContent = "";
  preview.classList.add("hidden");
  employeePhoto.value = "";
}

employeePhoto.addEventListener("change", () => {
  const file = employeePhoto.files?.[0];
  if (file) setPhotoFile(file);
});

document.getElementById("clearPhotoButton").addEventListener("click", clearPhoto);

async function compressPhoto(file) {
  let bitmap;
  try {
    bitmap = await createImageBitmap(file);
    const scale = Math.min(1, 1280 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    canvas.getContext("2d", { alpha: false }).drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    for (const quality of [0.86, 0.76, 0.66, 0.56]) {
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", quality));
      if (!blob) {
        throw new Error("Browser gagal mengubah foto ke JPEG. Pilih JPG atau PNG lain.");
      }
      if (blob.size <= 4 * 1024 * 1024) {
        return new File([blob], `${file.name.replace(/\.[^.]+$/, "") || "employee"}.jpg`, { type: "image/jpeg" });
      }
    }
    throw new Error("Foto masih terlalu besar setelah diperkecil. Pilih foto dengan ukuran lebih kecil.");
  } catch (error) {
    if (error instanceof Error && error.message) throw error;
    throw new Error("Foto tidak dapat dibaca browser. Pilih JPG atau PNG lain.");
  } finally {
    bitmap?.close();
  }
}

employeeForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = employeePhoto.files?.[0];
  if (!file) {
    setFeedback(employeeMessage, "Pilih atau ambil foto wajah terlebih dahulu.", "error");
    return;
  }
  const button = document.getElementById("saveEmployeeButton");
  button.disabled = true;
  setFeedback(employeeMessage, "Menyiapkan foto dan mendaftarkan karyawan...");
  try {
    const compressed = await compressPhoto(file);
    const form = new FormData();
    form.append("name", document.getElementById("employeeNameInput").value.trim());
    form.append("employee_id", document.getElementById("employeeIdInput").value.trim());
    form.append("department", document.getElementById("employeeDepartmentInput").value.trim() || "Umum");
    form.append("photo", compressed, compressed.name);
    const result = await api("/api/employees", { method: "POST", body: form });
    employeeForm.reset();
    clearPhoto();
    await stopCaptureCamera();
    await loadAdminData();
    switchView("employees");
    setNotice(result.message || "Karyawan berhasil didaftarkan.", "success");
  } catch (error) {
    setFeedback(employeeMessage, error.message, "error");
  } finally {
    button.disabled = false;
  }
});

async function stopCaptureCamera() {
  if (captureStream) captureStream.getTracks().forEach((track) => track.stop());
  captureStream = null;
  captureVideo.srcObject = null;
  capturePanel.classList.add("hidden");
  document.getElementById("capturePhotoButton").disabled = false;
}

document.getElementById("capturePhotoButton").addEventListener("click", async () => {
  try {
    captureStream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: "user" } });
    captureVideo.srcObject = captureStream;
    await captureVideo.play();
    capturePanel.classList.remove("hidden");
    document.getElementById("capturePhotoButton").disabled = true;
  } catch (error) {
    setFeedback(employeeMessage, error.name === "NotAllowedError" ? "Izin kamera ditolak. Izinkan kamera atau pilih foto dari perangkat." : "Kamera tidak dapat dibuka. Pilih foto dari perangkat.", "error");
  }
});

document.getElementById("takePhotoButton").addEventListener("click", async () => {
  if (!captureStream || !captureVideo.videoWidth) return;
  const canvas = document.createElement("canvas");
  const scale = Math.min(1, 1280 / Math.max(captureVideo.videoWidth, captureVideo.videoHeight));
  canvas.width = Math.round(captureVideo.videoWidth * scale);
  canvas.height = Math.round(captureVideo.videoHeight * scale);
  canvas.getContext("2d", { alpha: false }).drawImage(captureVideo, 0, 0, canvas.width, canvas.height);
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.82));
  if (!blob) {
    setFeedback(employeeMessage, "Browser tidak dapat menyimpan foto. Pilih file foto dari perangkat.", "error");
    return;
  }
  const file = new File([blob], "foto-karyawan.jpg", { type: "image/jpeg" });
  const transfer = new DataTransfer();
  transfer.items.add(file);
  employeePhoto.files = transfer.files;
  setPhotoFile(file);
  setFeedback(employeeMessage, "Foto siap didaftarkan.");
  await stopCaptureCamera();
});

document.getElementById("closeCaptureButton").addEventListener("click", stopCaptureCamera);

settingsForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = document.getElementById("saveSettingsButton");
  button.disabled = true;
  setFeedback(settingsMessage, "Menyimpan pengaturan...");
  const payload = {
    recognition_mode: document.getElementById("cfgRecognitionMode").value,
    similarity_threshold: Number(document.getElementById("cfgThreshold").value),
    face_cosine_threshold: Number(document.getElementById("cfgCosineThreshold").value),
    cooldown_seconds: Number(document.getElementById("cfgCooldown").value),
    confirm_frames: Number(document.getElementById("cfgConfirmFrames").value),
    enable_liveness: document.getElementById("cfgLiveness").checked,
    allow_local_fallback: document.getElementById("cfgFallback").checked,
    apilogy_base_url: document.getElementById("cfgApilogyUrl").value.trim(),
    sheets_mode: document.getElementById("cfgSheetsMode").value,
    summary_tab_name: document.getElementById("cfgSummaryTab").value.trim(),
    log_tab_name: document.getElementById("cfgLogTab").value.trim(),
    google_sheet_id: document.getElementById("cfgSheetId").value.trim(),
    sheet_gid: document.getElementById("cfgSheetGid").value.trim(),
    google_service_account_json: document.getElementById("cfgServiceAccount").value.trim(),
  };
  for (const [field, inputId] of [
    ["apilogy_api_key", "cfgApilogyKey"],
    ["sheets_webhook_url", "cfgWebhookUrl"],
    ["sheets_webhook_token", "cfgWebhookToken"],
  ]) {
    const value = document.getElementById(inputId).value.trim();
    if (value) payload[field] = value;
  }
  try {
    const response = await api("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    populateSettings(response.settings);
    setFeedback(settingsMessage, "Pengaturan berhasil disimpan.", "success");
  } catch (error) {
    setFeedback(settingsMessage, error.message, "error");
  } finally {
    button.disabled = false;
  }
});

document.getElementById("loadScriptButton").addEventListener("click", async () => {
  const details = document.getElementById("scriptDetails");
  const code = document.getElementById("appsScriptCode");
  try {
    const response = await api("/api/apps-script");
    code.textContent = response.code || "Kode Apps Script tidak tersedia.";
    details.classList.remove("hidden");
    details.open = true;
  } catch (error) {
    setFeedback(settingsMessage, error.message, "error");
  }
});

window.addEventListener("beforeunload", () => {
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  if (captureStream) captureStream.getTracks().forEach((track) => track.stop());
});

boot();
