/**
 * Google Apps Script Webhook untuk Spreadsheet "Monitoring"
 * Link Sheet: https://docs.google.com/spreadsheets/d/ID_SHEET_ANDA/edit
 *
 * Otomatis menyesuaikan tabel "Daftar Hadir" (Kolom I ke kanan):
 * - Baris Header (misal I5 = "Tanggal", J5 = "Eko Prasetyo Adi Nugroho", K5 = "Alamsyah Sahlan", dst.)
 * - Jika ada karyawan baru yang belum ada kolom namanya di sebelah kanan, otomatis ditambahkan kolom baru.
 * - Mencari baris tanggal hari ini di kolom Tanggal (misal 10/27/2026) dan mengubah sel karyawan menjadi "Hadir".
 *
 * Cara pasang (cukup 1x):
 * 1. Di Google Sheet "Monitoring", klik menu Extensions -> Apps Script
 * 2. Hapus isi yang ada, lalu Paste kode ini -> klik Save
 * 3. Klik Deploy -> New deployment -> pilih type "Web app"
 * 4. Execute as: Me | Who has access: Anyone -> Klik Deploy
 * 5. Copy Web App URL dan tempel ke "Google Apps Script Webhook URL" di web aplikasi.
 *
 * Penyimpanan karyawan (EMPLOYEE_STORE=sheets, wajib untuk Vercel):
 * - Data karyawan + foto (base64) + embedding disimpan di tab "Karyawan" (dibuat otomatis).
 * - Setelah memperbarui kode ini: Deploy -> Manage deployments -> Edit (ikon pensil) -> Version: New version -> Deploy.
 *   URL Web App tetap sama.
 *
 * Token pengaman (sangat disarankan, karena Web App berakses "Anyone"):
 * - Apps Script -> Project Settings -> Script Properties -> tambah WEBHOOK_TOKEN = teks acak panjang (min. 24 karakter).
 * - Isi nilai yang sama di server aplikasi sebagai SHEETS_WEBHOOK_TOKEN.
 * - Tanpa WEBHOOK_TOKEN, siapa pun yang tahu URL Web App bisa membaca foto/embedding karyawan dan menulis ke Sheet.
 */

function tokenOk_(supplied) {
  var expected = PropertiesService.getScriptProperties().getProperty("WEBHOOK_TOKEN");
  return !expected || String(supplied || "") === expected;
}

function parseTargetDate_(dateStr) {
  // dateStr format dari aplikasi: "YYYY-MM-DD" (misal "2026-10-27") atau "MM/DD/YYYY"
  if (!dateStr) {
    var now = new Date();
    return { y: now.getFullYear(), m: now.getMonth() + 1, d: now.getDate() };
  }
  var s = String(dateStr).trim();
  var iso = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/);
  if (iso) {
    return { y: parseInt(iso[1], 10), m: parseInt(iso[2], 10), d: parseInt(iso[3], 10) };
  }
  var slash = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{2,4})/);
  if (slash) {
    var yr = parseInt(slash[3], 10);
    if (yr < 100) yr += 2000;
    return { y: yr, m: parseInt(slash[1], 10), d: parseInt(slash[2], 10) };
  }
  var dt = new Date(s);
  return { y: dt.getFullYear(), m: dt.getMonth() + 1, d: dt.getDate() };
}

function isSameDateCell_(cellVal, displayVal, target) {
  if (cellVal instanceof Date && !isNaN(cellVal.getTime())) {
    if (
      cellVal.getFullYear() === target.y &&
      cellVal.getMonth() + 1 === target.m &&
      cellVal.getDate() === target.d
    ) {
      return true;
    }
  }
  var txt = String(displayVal || cellVal || "").trim();
  if (!txt) return false;
  var m = txt.match(/^(\d{1,2})\/(\d{1,2})\/(\d{2,4})$/);
  if (m) {
    var a = parseInt(m[1], 10);
    var b = parseInt(m[2], 10);
    var y = parseInt(m[3], 10);
    if (y < 100) y += 2000;
    // Di sheet IT Support format tanggal adalah M/D/YYYY (10/27/2026)
    if (y === target.y && a === target.m && b === target.d) return true;
    if (y === target.y && b === target.m && a === target.d) return true;
  }
  var iso = txt.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/);
  if (iso) {
    return (
      parseInt(iso[1], 10) === target.y &&
      parseInt(iso[2], 10) === target.m &&
      parseInt(iso[3], 10) === target.d
    );
  }
  return false;
}

function findSheetByGidOrName_(ss, data) {
  var sheets = ss.getSheets();
  var dept = String(data.department || "").trim().toLowerCase();
  var tabName = String(data.summary_tab || "IT Support").trim().toLowerCase();
  var targetGid = Number(data.sheet_gid);

  // 1. Jika departemen cocok dengan nama tab (misal "IT Support", "GA", "Marcom", "BCLS")
  if (dept) {
    for (var i = 0; i < sheets.length; i++) {
      if (sheets[i].getName().trim().toLowerCase() === dept) return sheets[i];
    }
  }
  // 2. Cek apakah nama karyawan sudah ada di tabel Daftar Hadir salah satu tab
  var empNameLower = String(data.name || "").trim().toLowerCase();
  if (empNameLower) {
    for (var j = 0; j < sheets.length; j++) {
      var sh = sheets[j];
      if (sh.getName() === EMPLOYEE_TAB_) continue;
      var maxR = Math.min(8, sh.getLastRow());
      var maxC = Math.min(20, sh.getLastColumn());
      if (maxR > 0 && maxC > 0) {
        var topVals = sh.getRange(1, 1, maxR, maxC).getDisplayValues();
        for (var r = 0; r < topVals.length; r++) {
          for (var c = 0; c < topVals[r].length; c++) {
            if (String(topVals[r][c] || "").trim().toLowerCase() === empNameLower) {
              return sh;
            }
          }
        }
      }
    }
  }
  // 3. Cek berdasarkan summary_tab atau gid tab ringkasan
  for (var k = 0; k < sheets.length; k++) {
    if (sheets[k].getName().trim().toLowerCase() === tabName) return sheets[k];
  }
  for (var m = 0; m < sheets.length; m++) {
    if (sheets[m].getSheetId() === targetGid) return sheets[m];
  }
  return sheets[0];
}

function updateDaftarHadirMatrix_(sheet, data) {
  var lastRow = Math.max(sheet.getLastRow(), 10);
  var lastCol = Math.max(sheet.getLastColumn(), 12);
  var values = sheet.getRange(1, 1, lastRow, lastCol).getValues();
  var displays = sheet.getRange(1, 1, lastRow, lastCol).getDisplayValues();

  // Cari kolom & baris "Tanggal" pada tabel "Daftar Hadir" (biasanya Kolom I / indeks 8, Baris 4 atau 5)
  var dateColIdx = 8; // 0-based: Kolom I
  var headerRowIdx = 4; // 0-based: Baris 5

  var foundDaftarHadir = false;
  for (var r = 0; r < Math.min(10, displays.length); r++) {
    for (var c = 0; c < displays[r].length; c++) {
      if (String(displays[r][c] || "").trim().toLowerCase() === "daftar hadir") {
        dateColIdx = c;
        for (var hr = r + 1; hr < Math.min(r + 6, displays.length); hr++) {
          if (String(displays[hr][c] || "").trim().toLowerCase() === "tanggal") {
            headerRowIdx = hr;
            foundDaftarHadir = true;
            break;
          }
        }
        break;
      }
    }
    if (foundDaftarHadir) break;
  }

  // Fallback: cari "Tanggal" di kolom H..K jika label "Daftar Hadir" bergeser
  if (!foundDaftarHadir) {
    for (var r2 = 0; r2 < Math.min(10, displays.length); r2++) {
      for (var c2 = 6; c2 < displays[r2].length; c2++) {
        if (String(displays[r2][c2] || "").trim().toLowerCase() === "tanggal") {
          dateColIdx = c2;
          headerRowIdx = r2;
          foundDaftarHadir = true;
          break;
        }
      }
      if (foundDaftarHadir) break;
    }
  }

  // Cari kolom nama karyawan di baris header (mulai dari dateColIdx + 1, yaitu Kolom J, K, L, ...)
  var targetName = String(data.name || "").trim();
  var targetNameLower = targetName.toLowerCase();
  var empColIdx = -1;
  var lastFilledHeaderCol = dateColIdx;

  for (var col = dateColIdx + 1; col < displays[headerRowIdx].length; col++) {
    var colHeader = String(displays[headerRowIdx][col] || "").trim();
    if (colHeader) {
      lastFilledHeaderCol = col;
      var colLower = colHeader.toLowerCase();
      if (colLower === targetNameLower || colLower.indexOf(targetNameLower) !== -1 || targetNameLower.indexOf(colLower) !== -1) {
        empColIdx = col;
        break;
      }
    }
  }

  // Jika karyawan baru belum punya kolom di Daftar Hadir, buat kolom baru di sebelah kanan!
  if (empColIdx === -1) {
    empColIdx = lastFilledHeaderCol + 1;
    sheet.getRange(headerRowIdx + 1, empColIdx + 1).setValue(targetName);
  }

  // Jika aksi "enroll", pastikan kolom nama dan status awal hari ini ("Belum Hadir") ikut terbuat
  if (data.action === "enroll" && !data.status) {
    data.status = "Belum Hadir";
  }

  // Cari baris tanggal hari ini di bawah headerRowIdx pada kolom dateColIdx
  var targetDate = parseTargetDate_(data.date);
  var dateRowIdx = -1;
  var firstEmptyDateRowIdx = -1;

  for (var dr = headerRowIdx + 1; dr < displays.length; dr++) {
    var dDisp = String(displays[dr][dateColIdx] || "").trim();
    var nextColDisp = String(displays[dr][dateColIdx + 1] || "").trim();
    // Berhenti sebelum baris persentase (misal "90,00%" atau "100.00%")
    if (!dDisp && nextColDisp.indexOf("%") !== -1) {
      break;
    }
    if (!dDisp) {
      if (firstEmptyDateRowIdx === -1) firstEmptyDateRowIdx = dr;
      continue;
    }
    if (isSameDateCell_(values[dr][dateColIdx], dDisp, targetDate)) {
      dateRowIdx = dr;
      break;
    }
  }

  // Jika tanggal hari ini belum ada di kolom Tanggal, tambahkan baris tanggal baru (M/D/YYYY)
  if (dateRowIdx === -1) {
    dateRowIdx = firstEmptyDateRowIdx !== -1 ? firstEmptyDateRowIdx : lastRow;
    var formattedDate = targetDate.m + "/" + targetDate.d + "/" + targetDate.y;
    sheet.getRange(dateRowIdx + 1, dateColIdx + 1).setValue(formattedDate);
  }

  var targetCell = sheet.getRange(dateRowIdx + 1, empColIdx + 1);
  var currentVal = String(targetCell.getDisplayValue() || "").trim();
  var statusVal = data.status || "Hadir";
  if (statusVal === "Hadir" && data.time) {
    statusVal = "Hadir " + String(data.time).substring(0, 5); // jam absen, mis. "Hadir 08:15"
  }
  // Jangan menimpa status Hadir yang sudah ada: jam absen pertama yang dipakai.
  var keepExisting = /^hadir/i.test(currentVal);
  if (!keepExisting) targetCell.setValue(statusVal);

  var lastDateRowIdx = headerRowIdx;
  for (var lr = headerRowIdx + 1; lr < Math.max(displays.length, dateRowIdx + 1); lr++) {
    if (lr === dateRowIdx || (lr < displays.length && String(displays[lr][dateColIdx] || "").trim())) lastDateRowIdx = lr;
    else if (lr < displays.length && String(displays[lr][dateColIdx + 1] || "").indexOf("%") !== -1) break;
  }
  formatDaftarHadir_(sheet, headerRowIdx + 1, dateColIdx + 1, Math.max(lastFilledHeaderCol, empColIdx) + 1, lastDateRowIdx + 1);

  return {
    sheet: sheet.getName(),
    cell: targetCell.getA1Notation(),
    dateRow: dateRowIdx + 1,
    employeeCol: empColIdx + 1,
    status: keepExisting ? currentVal : statusVal,
    unchanged: keepExisting
  };
}

// Rapikan tabel: header karyawan baru ikut gaya header "Tanggal", tanggal seragam, status Hadir hijau.
function formatDaftarHadir_(sheet, headerRow, dateCol, lastCol, lastRow) {
  var nCols = lastCol - dateCol;
  if (nCols > 0) {
    sheet.getRange(headerRow, dateCol).copyTo(sheet.getRange(headerRow, dateCol + 1, 1, nCols), { formatOnly: true });
  }
  var nRows = lastRow - headerRow;
  if (nRows <= 0) return;
  sheet.getRange(headerRow + 1, dateCol, nRows, 1).setNumberFormat("M/d/yyyy").setHorizontalAlignment("center");
  if (nCols <= 0) return;
  var statusRange = sheet.getRange(headerRow + 1, dateCol + 1, nRows, nCols);
  var vals = statusRange.getDisplayValues();
  var bgs = vals.map(function (row) {
    return row.map(function (v) {
      var s = String(v || "").trim().toLowerCase();
      if (s.indexOf("hadir") === 0) return "#d9ead3";
      if (s.indexOf("belum") === 0) return "#fce8e6";
      return null;
    });
  });
  statusRange.setBackgrounds(bgs).setHorizontalAlignment("center");
}

// Tab "Log Absensi": 1 baris per absen dengan timestamp lengkap.
function appendAttendanceLog_(data, result) {
  if (data.action !== "attendance" || String(data.status || "Hadir") !== "Hadir" || result.unchanged) return;
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var name = String(data.log_tab || "Log Absensi");
  var sh = ss.getSheetByName(name);
  var header = ["Timestamp", "Tanggal", "Jam", "ID Karyawan", "Nama", "Divisi", "Status", "Similarity (%)", "Provider", "Sel Daftar Hadir"];
  if (!sh) {
    sh = ss.insertSheet(name);
    sh.getRange(1, 1, 1, header.length).setValues([header]).setFontWeight("bold").setBackground("#134f5c").setFontColor("#ffffff");
    sh.setFrozenRows(1);
  }
  var row = [data.timestamp || "", data.date || "", data.time || "", data.employee_id || "", data.name || "", data.department || "",
    "Hadir", data.similarity == null ? "" : data.similarity, data.provider || "", result.sheet + "!" + result.cell];
  sh.getRange(sh.getLastRow() + 1, 1, 1, row.length).setNumberFormat("@").setValues([row.map(String)]);
}

var EMPLOYEE_TAB_ = "Karyawan";
var EMPLOYEE_COLS_ = ["employee_id", "name", "department", "created_at", "detector", "embedding", "photo_b64"];

function jsonOut_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function employeeSheet_() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sh = ss.getSheetByName(EMPLOYEE_TAB_);
  if (!sh) {
    sh = ss.insertSheet(EMPLOYEE_TAB_);
    sh.getRange(1, 1, 1, EMPLOYEE_COLS_.length).setValues([EMPLOYEE_COLS_]);
    sh.setFrozenRows(1);
  }
  return sh;
}

function listEmployees_() {
  var sh = employeeSheet_();
  var lastRow = sh.getLastRow();
  if (lastRow < 2) return [];
  var rows = sh.getRange(2, 1, lastRow - 1, EMPLOYEE_COLS_.length).getDisplayValues();
  var out = [];
  for (var i = 0; i < rows.length; i++) {
    if (!String(rows[i][0] || "").trim()) continue;
    var rec = {};
    for (var c = 0; c < EMPLOYEE_COLS_.length; c++) rec[EMPLOYEE_COLS_[c]] = rows[i][c];
    out.push(rec);
  }
  return out;
}

function findEmployeeRow_(sh, employeeId) {
  var lastRow = sh.getLastRow();
  if (lastRow < 2) return -1;
  var ids = sh.getRange(2, 1, lastRow - 1, 1).getDisplayValues();
  for (var i = 0; i < ids.length; i++) {
    if (String(ids[i][0]).trim() === String(employeeId).trim()) return i + 2;
  }
  return -1;
}

function upsertEmployee_(emp) {
  var sh = employeeSheet_();
  var row = findEmployeeRow_(sh, emp.employee_id);
  if (row === -1) row = sh.getLastRow() + 1;
  var values = EMPLOYEE_COLS_.map(function (k) { return emp[k] == null ? "" : String(emp[k]); });
  var range = sh.getRange(row, 1, 1, EMPLOYEE_COLS_.length);
  range.setNumberFormat("@"); // simpan apa adanya (ID/tanggal tidak diubah format)
  range.setValues([values]);
  return { row: row };
}

function deleteEmployee_(employeeId) {
  var sh = employeeSheet_();
  var row = findEmployeeRow_(sh, employeeId);
  if (row !== -1) sh.deleteRow(row);
  return { deleted: row !== -1 };
}

function doGet(e) {
  var action = (e && e.parameter && e.parameter.action) || "ping";
  if (!tokenOk_(e && e.parameter && e.parameter.token)) return jsonOut_({ ok: false, error: "unauthorized" });
  try {
    if (action === "list_employees") return jsonOut_({ ok: true, employees: listEmployees_() });
    return jsonOut_({ ok: true, employee_store: true });
  } catch (err) {
    return jsonOut_({ ok: false, error: String(err) });
  }
}

function doPost(e) {
  var lock = LockService.getScriptLock();
  lock.tryLock(10000);
  try {
    var data = JSON.parse(e.postData.contents);
    if (!tokenOk_(data.token)) return jsonOut_({ ok: false, error: "unauthorized" });
    if (data.action === "upsert_employee") return jsonOut_({ ok: true, result: upsertEmployee_(data.employee || {}) });
    if (data.action === "delete_employee") return jsonOut_({ ok: true, result: deleteEmployee_(data.employee_id) });
    var ss = SpreadsheetApp.getActiveSpreadsheet();
    var targetSheet = findSheetByGidOrName_(ss, data);
    var res = updateDaftarHadirMatrix_(targetSheet, data);
    appendAttendanceLog_(data, res);

    return ContentService.createTextOutput(JSON.stringify({ ok: true, result: res }))
      .setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(JSON.stringify({ ok: false, error: String(err) }))
      .setMimeType(ContentService.MimeType.JSON);
  } finally {
    lock.releaseLock();
  }
}
