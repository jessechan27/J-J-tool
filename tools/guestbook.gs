/**
 * 心情留言區後端（Google Apps Script）：留言存在這份 Google 試算表。
 *
 * 開通步驟（用老師的 Google 帳號，只需做一次）
 * 1. 新增一份 Google 試算表 → 擴充功能 → Apps Script，把本檔全部內容貼上並存檔。
 * 2. 部署 → 新增部署作業 → 類型選「網頁應用程式」
 *    執行身分：我；誰可以存取：所有人 → 部署，並依畫面授權。
 * 3. 複製 /exec 結尾的網址，填到 static/index.html 的 #page-mood data-api="…"。
 * 4. 執行 python tools/build_single.py 重新打包。
 *
 * 管理：在試算表「隱藏」欄填任何字，該則留言就不會顯示在網站上；也可以直接刪除整列。
 */
const SHEET = "留言";
const HEAD = ["時間", "暱稱", "心情", "留言", "隱藏"];
const MOODS = ["😆", "🥹", "🤯", "😴", "💪", "❤️"];
const SHOW = 300;   // 網站最多顯示最新幾則

function sheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(SHEET);
  if (!sh) { sh = ss.insertSheet(SHEET); sh.appendRow(HEAD); sh.setFrozenRows(1); }
  return sh;
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function list_() {
  const sh = sheet_(), last = sh.getLastRow();
  if (last < 2) return [];
  return sh.getRange(2, 1, last - 1, HEAD.length).getValues()
    .filter((r) => r[3] !== "" && r[4] === "")
    .slice(-SHOW).reverse()
    .map((r) => ({ time: r[0] instanceof Date ? r[0].toISOString() : "", name: String(r[1]), mood: String(r[2]), text: String(r[3]) }));
}

function doGet() {
  return json_({ ok: true, messages: list_() });
}

function doPost(e) {
  const lock = LockService.getScriptLock();
  try {
    lock.waitLock(20000);
    const b = JSON.parse(e.postData.contents);
    const text = String(b.text || "").trim().slice(0, 500);
    const name = String(b.name || "").trim().slice(0, 20) || "匿名同學";
    const mood = MOODS.indexOf(b.mood) >= 0 ? b.mood : MOODS[0];
    if (!text) return json_({ ok: false, error: "請先寫下留言" });
    // 開頭加 ' 讓試算表一律當文字，避免 =、+ 開頭的內容被當成公式執行
    sheet_().appendRow([new Date(), "'" + name, mood, "'" + text, ""]);
    SpreadsheetApp.flush();
    return json_({ ok: true, messages: list_() });
  } catch (err) {
    return json_({ ok: false, error: "留言沒有存成功，請稍後再試" });
  } finally {
    lock.releaseLock();
  }
}
