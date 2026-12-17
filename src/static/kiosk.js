const video = document.getElementById("cameraVideo");
const cameraFrame = document.getElementById("cameraFrame");
const cameraState = document.getElementById("cameraState");
const cameraPlaceholder = document.getElementById("cameraPlaceholder");
const placeholderTitle = document.getElementById("placeholderTitle");
const placeholderCopy = document.getElementById("placeholderCopy");
const btnCamera = document.getElementById("btnCamera");
const btnScan = document.getElementById("btnScan");
const autoScan = document.getElementById("autoScan");
const resultHeading = document.getElementById("resultHeading");
const resultMessage = document.getElementById("resultMessage");
const resultIcon = document.getElementById("resultIcon");
const attendanceRecord = document.getElementById("attendanceRecord");
const syncMessage = document.getElementById("syncMessage");
const faceGuide = document.getElementById("faceGuide");
const guideHint = document.getElementById("guideHint");

const GUIDE_HINTS = {
  idle: "Dekatkan wajah sampai mengisi oval",
  far: "Terlalu jauh — mendekat ke kamera",
  ok: "Kehadiran tercatat",
};

let cameraStream = null;
let scanTimer = null;
let scanInFlight = false;

function setGuide(state) {
  faceGuide.classList.toggle("is-far", state === "far");
  faceGuide.classList.toggle("is-ok", state === "ok");
  guideHint.classList.toggle("is-far", state === "far");
  guideHint.classList.toggle("is-ok", state === "ok");
  guideHint.textContent = GUIDE_HINTS[state] || GUIDE_HINTS.idle;
}

function updateTime() {
  const now = new Intl.DateTimeFormat("id-ID", {
    timeZone: "Asia/Makassar",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date());
  document.getElementById("liveTime").textContent = `${now} WITA`;
}

function setCameraState(label, live) {
  cameraState.textContent = label;
  cameraState.classList.toggle("is-live", live);
  cameraFrame.classList.toggle("is-live", live);
}

const RESULT_ICON_PATHS = {
  success: "M8.5 12.5l2.5 2.5 5-5.5M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
  error: "M12 8v4m0 4h.01M10.3 3.9 1.8 18.2A2 2 0 0 0 3.5 21h17a2 2 0 0 0 1.7-2.8L13.7 3.9a2 2 0 0 0-3.4 0Z",
  notice: "M12 16v-4m0-4h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
  working: "M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
};

function setResultIcon(kind) {
  resultIcon.className = `result-icon result-icon-${kind}`;
  document.getElementById("resultIconPath").setAttribute("d", RESULT_ICON_PATHS[kind] || RESULT_ICON_PATHS.notice);
}

function setResult(kind, title, message) {
  resultHeading.textContent = title;
  resultMessage.textContent = message;
  setResultIcon(kind);
  attendanceRecord.classList.add("hidden");
  syncMessage.classList.add("hidden");
}

function showAttendance(payload) {
  const employee = payload.employee || {};
  resultHeading.textContent = "Kehadiran tercatat";
  resultMessage.textContent = payload.message || "Absensi berhasil dicatat.";
  setResultIcon("success");
  document.getElementById("employeeName").textContent = employee.name || "Karyawan";
  document.getElementById("employeeDepartment").textContent = employee.department || "Umum";
  document.getElementById("attendanceTime").textContent = new Intl.DateTimeFormat("id-ID", {
    timeZone: "Asia/Makassar",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date()) + " WITA";
  attendanceRecord.classList.remove("hidden");

  const sync = payload.sheets || {};
  if (sync.synced === false && sync.mode !== "local_only") {
    syncMessage.textContent = sync.detail || "Absensi tercatat lokal, tetapi belum tersinkron ke Google Sheet.";
    syncMessage.classList.remove("hidden");
  }
}

async function readJson(response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || "Permintaan gagal. Coba lagi.");
  }
  return data;
}

async function pollVerification(jobId) {
  for (let attempt = 0; attempt < 40; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, 400));
    const response = await fetch(`/api/scan/status/${encodeURIComponent(jobId)}`, {
      cache: "no-store",
    });
    const job = await readJson(response);
    if (job.status === "verified" || job.status === "rejected") {
      return job.result || {};
    }
  }
  throw new Error("Pemeriksaan masih berlangsung. Tunggu sebentar lalu periksa status kembali.");
}

async function scanNow() {
  if (!cameraStream || scanInFlight || video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) {
    return;
  }
  scanInFlight = true;
  btnScan.disabled = true;
  setCameraState("Memeriksa", true);
  setResult("working", "Sedang memeriksa", "Tetap hadap kamera sampai pemeriksaan selesai.");

  try {
    const canvas = document.getElementById("captureCanvas");
    const maxWidth = 960;
    const scale = Math.min(1, maxWidth / video.videoWidth);
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    canvas.getContext("2d", { alpha: false }).drawImage(video, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.82));
    if (!blob) {
      throw new Error("Kamera tidak dapat menyiapkan gambar. Muat ulang halaman lalu coba lagi.");
    }

    const form = new FormData();
    form.append("frame", blob, "attendance.jpg");
    const response = await fetch("/api/scan", { method: "POST", body: form, cache: "no-store" });
    let result = await readJson(response);
    if (result.verifying_remote && result.job_id) {
      setCameraState("Memeriksa", true);
      setResult("working", "Sedang memeriksa", "Verifikasi keamanan sedang diselesaikan.");
      result = await pollVerification(result.job_id);
    }

    if (result.recognized && result.employee) {
      showAttendance(result);
      setGuide("ok");
      setCameraState("Kamera aktif", true);
    } else if (result.too_far) {
      setGuide("far");
      setResult("notice", "Wajah terlalu jauh", result.message || "Mendekat sampai wajah mengisi oval, lalu coba lagi.");
      setCameraState("Kamera aktif", true);
    } else {
      setGuide("idle");
      const title = result.face_detected ? "Wajah belum terverifikasi" : "Wajah belum terlihat";
      setResult("notice", title, result.message || "Atur posisi wajah dan coba lagi.");
      setCameraState("Kamera aktif", true);
    }
  } catch (error) {
    setGuide("idle");
    setResult("error", "Pemeriksaan gagal", error.message || "Tidak dapat menghubungi layanan absensi.");
    setCameraState(cameraStream ? "Kamera aktif" : "Kamera mati", Boolean(cameraStream));
  } finally {
    scanInFlight = false;
    btnScan.disabled = !cameraStream;
    if (autoScan.checked && cameraStream) {
      scheduleAutoScan();
    }
  }
}

function scheduleAutoScan() {
  clearTimeout(scanTimer);
  if (autoScan.checked && cameraStream) {
    scanTimer = setTimeout(scanNow, 1800);
  }
}

async function startCamera() {
  if (cameraStream) {
    cameraStream.getTracks().forEach((track) => track.stop());
    cameraStream = null;
    video.srcObject = null;
    cameraPlaceholder.classList.remove("hidden");
    placeholderTitle.textContent = "Kamera belum dinyalakan";
    placeholderCopy.textContent = "Izinkan akses kamera untuk memulai absensi.";
    btnCamera.textContent = "Nyalakan kamera";
    btnScan.disabled = true;
    autoScan.disabled = true;
    autoScan.checked = false;
    clearTimeout(scanTimer);
    setCameraState("Kamera mati", false);
    setResult("notice", "Siap memeriksa", "Nyalakan kamera, lalu lihat ke arah kamera.");
    return;
  }

  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    placeholderTitle.textContent = "Kamera tidak tersedia";
    placeholderCopy.textContent = "Gunakan browser modern melalui HTTPS atau localhost.";
    setResult("error", "Kamera tidak tersedia", "Browser ini tidak menyediakan akses kamera. Buka melalui HTTPS atau localhost.");
    return;
  }

  btnCamera.disabled = true;
  btnCamera.textContent = "Menghubungkan kamera...";
  try {
    cameraStream = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } },
    });
    video.srcObject = cameraStream;
    await video.play();
    cameraPlaceholder.classList.add("hidden");
    setGuide("idle");
    btnCamera.textContent = "Matikan kamera";
    btnScan.disabled = false;
    autoScan.disabled = false;
    setCameraState("Kamera aktif", true);
    setResult("notice", "Siap memeriksa", "Lihat ke kamera, lalu tekan Periksa sekarang atau aktifkan pemeriksaan otomatis.");
    if (autoScan.checked) scheduleAutoScan();
  } catch (error) {
    cameraStream = null;
    const denied = error.name === "NotAllowedError" || error.name === "SecurityError";
    const message = denied
      ? "Akses kamera ditolak. Izinkan kamera untuk situs ini dari pengaturan browser, lalu coba lagi."
      : "Kamera tidak dapat dibuka. Pastikan kamera tidak dipakai aplikasi lain, lalu coba lagi.";
    placeholderTitle.textContent = denied ? "Izin kamera diperlukan" : "Kamera tidak dapat dibuka";
    placeholderCopy.textContent = message;
    setResult("error", denied ? "Izin kamera diperlukan" : "Kamera tidak tersedia", message);
    btnCamera.textContent = "Coba lagi";
    setCameraState("Kamera mati", false);
  } finally {
    btnCamera.disabled = false;
  }
}

btnCamera.addEventListener("click", startCamera);
btnScan.addEventListener("click", scanNow);
autoScan.addEventListener("change", () => {
  clearTimeout(scanTimer);
  if (autoScan.checked) scheduleAutoScan();
});
window.addEventListener("beforeunload", () => {
  clearTimeout(scanTimer);
  if (cameraStream) cameraStream.getTracks().forEach((track) => track.stop());
});

updateTime();
setInterval(updateTime, 30_000);
