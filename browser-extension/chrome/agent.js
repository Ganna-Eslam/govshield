// Table assistant page. It only talks to background.js (which holds the service token); it never
// builds HTML from the answer: everything is written with textContent.
(function () {
  const $ = (id) => document.getElementById(id);
  if (/[?&]embed=1\b/.test(location.search)) {
    document.body.classList.add("embed");
    try { window.parent.postMessage({ govshieldAgent: "ready" }, "*"); } catch (e) { /* standalone */ }
  }
  const MAX_BYTES = 5 * 1024 * 1024;
  const T = {
    ready: "جاهز.", working: "بيشتغل... (ممكن ياخد دقيقة)", pickFile: "اختار الجدول الأول.", askFirst: "اكتب سؤالك.",
    tooBig: "الجدول أكبر من 5 ميجا.", noRows: "مفيش نتيجة ظاهرة (يمكن اتخفت لحماية الخصوصية).",
    unsure: "أعمدة النظام مش متأكد من نوعها (اتعاملت كنص): ", keySaved: "اتحفظ المفتاح.", keyBad: "المفتاح مش بالشكل الصح.",
    fail: "تعذّر التنفيذ: ", rowsOut: "عدد الصفوف في الملف الناتج: ", download: "تنزيل الجدول الناتج (CSV)"
  };

  function send(message) {
    return new Promise((resolve, reject) => {
      chrome.runtime.sendMessage(message, (response) => {
        if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
        if (!response) return reject(new Error("no answer"));
        if (response.error) return reject(new Error(response.error));
        resolve(response.result);
      });
    });
  }

  function toBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    let bin = "";
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(bin);
  }

  function fill(parent, rows, head) {
    parent.textContent = "";
    const table = document.createElement("table");
    const thead = document.createElement("thead");
    const hr = document.createElement("tr");
    head.forEach((h) => { const th = document.createElement("th"); th.textContent = String(h); hr.appendChild(th); });
    thead.appendChild(hr);
    table.appendChild(thead);
    const tbody = document.createElement("tbody");
    rows.forEach((r) => {
      const tr = document.createElement("tr");
      r.forEach((c) => { const td = document.createElement("td"); td.textContent = c === null ? "" : String(c); tr.appendChild(td); });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    parent.appendChild(table);
  }

  function box(kind, text) {
    const d = document.createElement("div");
    d.className = "box " + kind;
    d.textContent = text;
    return d;
  }

  function show(data) {
    $("out").hidden = false;
    const plan = $("plan");
    plan.textContent = "";
    (data.plan || []).forEach((line) => { const li = document.createElement("li"); li.textContent = line; plan.appendChild(li); });
    const notices = $("notices");
    notices.textContent = "";
    (data.notices || []).forEach((n) => notices.appendChild(box("warn", n)));
    if (data.unsure_columns && data.unsure_columns.length) notices.appendChild(box("warn", T.unsure + data.unsure_columns.join(", ")));
    if (data.kind === "table") { showTable(data); return; }
    if (data.rows && data.rows.length) fill($("result"), data.rows, data.columns || []);
    else { $("result").textContent = ""; $("result").appendChild(box("warn", T.noRows)); }
  }

  function showTable(data) {
    const res = $("result");
    res.textContent = "";
    res.appendChild(box("ok", T.rowsOut + data.rows_out));
    if (data.preview && data.preview.length) {
      const holder = document.createElement("div");
      fill(holder, data.preview, data.columns || []);
      res.appendChild(holder);
    }
    try {
      const bin = atob(data.csv_b64 || "");
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([bytes], { type: "text/csv" }));
      a.download = String(data.filename || "result.csv").replace(/[^\w.\-]+/g, "_");
      a.textContent = T.download;
      a.className = "btn";
      a.style.cssText = "display:inline-block;margin-top:10px;padding:8px 14px;background:#14488a;color:#fff;border-radius:8px;text-decoration:none";
      res.appendChild(a);
    } catch (e) {
      res.appendChild(box("err", T.fail + "csv"));
    }
  }

  async function refreshStatus() {
    try {
      const s = await send({ type: "govshield.dataStatus" });
      $("setup").hidden = !!(s && s.available && s.llm_configured);
      if (s && !s.available) $("status").textContent = T.fail + (s.reason || "engine");
    } catch (e) {
      $("setup").hidden = true;
      $("status").textContent = T.fail + e.message;
    }
  }

  $("savekey").addEventListener("click", async () => {
    const key = $("key").value.trim();
    $("savekey").disabled = true;
    try {
      await send({ type: "govshield.dataKey", apiKey: key, model: $("model").value.trim(), provider: $("provider").value });
      $("key").value = "";
      $("keystatus").textContent = T.keySaved;
      await refreshStatus();
    } catch (e) {
      $("keystatus").textContent = T.keyBad;
    } finally {
      $("savekey").disabled = false;
    }
  });

  $("go").addEventListener("click", async () => {
    const file = $("file").files[0];
    const question = $("question").value.trim();
    $("out").hidden = true;
    if (!file) { $("status").textContent = T.pickFile; return; }
    if (!question) { $("status").textContent = T.askFirst; return; }
    if (file.size > MAX_BYTES) { $("status").textContent = T.tooBig; return; }
    $("go").disabled = true;
    $("status").textContent = T.working;
    try {
      const b64 = toBase64(await file.arrayBuffer());
      const data = await send({ type: "govshield.dataAsk", b64, name: file.name, question, lang: $("lang").value });
      if (data && data.status === "ok") { $("status").textContent = T.ready; show(data); }
      else {
        $("status").textContent = "";
        $("out").hidden = false;
        $("plan").textContent = "";
        $("notices").textContent = "";
        $("result").textContent = "";
        $("result").appendChild(box("err", ((data && data.message) || T.fail + "unknown") + (data && data.detail ? " [" + String(data.detail).slice(0, 60) + "]" : "")));
        if (data && data.code === "NO_API_KEY") $("setup").hidden = false;
      }
    } catch (e) {
      $("status").textContent = T.fail + e.message;
    } finally {
      $("go").disabled = false;
    }
  });

  refreshStatus();
})();
