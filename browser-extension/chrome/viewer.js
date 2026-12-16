// GovShield PDF viewer: a PDF opened in the browser is shown here in its masked form only.
// The original is shown only after the PIN. Fail closed: if the file cannot be masked, nothing is shown.
const MAX = 5 * 1024 * 1024;
const $ = (id) => document.getElementById(id);
const src = new URLSearchParams(location.search).get("src") || "";
let maskedUrl = null, originalUrl = null;

function fail(text) {
  $("bar").className = "bad";
  $("title").textContent = "GovShield منع عرض الملف";
  $("err").style.display = "block";
  $("err").textContent = text + " ما اتعرضش حاجة.";
}
function b64(u8) { let s = ""; for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000)); return btoa(s); }
function ask(msg) {
  return new Promise((ok, no) => chrome.runtime.sendMessage(msg, (r) => {
    const e = chrome.runtime.lastError;
    if (e) return no(new Error(e.message));
    if (!r || r.error || !r.result) return no(new Error((r && r.error) || "no answer"));
    ok(r.result);
  }));
}
function show(url) { const v = $("view"); v.hidden = false; v.src = url; }

(async () => {
  if (!/^(https?|file):\/\//i.test(src)) return fail("الرابط مش مدعوم.");
  const name = decodeURIComponent(src.split(/[?#]/)[0].split("/").pop() || "file.pdf");
  let buf;
  try {
    const r = await fetch(src);
    if (!r.ok) throw new Error("HTTP " + r.status);
    buf = new Uint8Array(await r.arrayBuffer());
  } catch (e) {
    return fail(/^file:/i.test(src)
      ? "مش قادر أقرأ الملف. فعّل \"Allow access to file URLs\" للإضافة من chrome://extensions."
      : "مش قادر أنزّل الملف (" + e.message + ").");
  }
  if (buf.length === 0 || buf.length > MAX) return fail("حجم الملف مش مناسب (الحد 5 MB).");
  if (String.fromCharCode(...buf.subarray(0, 5)) !== "%PDF-") return fail("الملف مش PDF سليم.");
  originalUrl = URL.createObjectURL(new Blob([buf], { type: "application/pdf" }));
  let res;
  try {
    res = await ask({ type: "govshield.maskFile", name, mime: "application/pdf", b64: b64(buf), conversationId: "viewer" });
  } catch (e) { return fail("الخدمة المحلية مش شغالة أو رفضت الملف (" + e.message + ")."); }
  if (res.status !== "protected" || !res.b64) return fail("الخدمة المحلية رفضت الملف.");
  const bin = atob(res.b64), out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  maskedUrl = URL.createObjectURL(new Blob([out], { type: "application/pdf" }));
  const n = res.detections_count || 0;
  $("title").textContent = "🔒 GovShield: " + name + " · " + (n ? "اتحجب " + n + " عنصر حساس" : "مفيش بيانات حساسة اتلاقت");
  $("orig").hidden = false;
  show(maskedUrl);
})();

$("orig").addEventListener("click", () => { $("pinrow").style.display = "flex"; $("orig").hidden = true; $("pin").focus(); });
$("go").addEventListener("click", async () => {
  const r = await GSPin.verify($("pin").value); $("pin").value = "";
  if (!r.ok) { $("title").textContent = r.unset ? "لسه ما اتحددش PIN (من إعدادات الإضافة)." : r.wait ? "استنى " + r.wait + " ثانية." : "الـPIN غلط."; return; }
  $("bar").className = "warn"; $("pinrow").style.display = "none"; $("back").hidden = false;
  $("title").textContent = "👁 ده الملف الأصلي (على شاشتك بس)";
  show(originalUrl);
});
$("back").addEventListener("click", () => { location.reload(); });
