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
    fail: "تعذّر التنفيذ: ", rowsOut: "عدد الصفوف في الملف الناتج: ", noAudit: "لسه ما اتبعتش أي طلب للنموذج.", noPanel: "مفيش بيانات ظاهرة في الرسم ده.", dlPng: "تنزيل اللوحة (PNG)", dlSvg: "تنزيل (SVG)", download: "تنزيل الجدول الناتج (CSV)"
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
    if (data.kind === "dashboard") { showDashboard(data); return; }
    if (data.rows && data.rows.length) fill($("result"), data.rows, data.columns || []);
    else { $("result").textContent = ""; $("result").appendChild(box("warn", T.noRows)); }
  }

  // ---- dashboard: every chart is drawn here from the protected rows; text only goes in as textContent.
  const NS = "http://www.w3.org/2000/svg";
  const COLORS = ["#2563eb", "#f97316", "#16a34a", "#9333ea", "#dc2626", "#0891b2", "#ca8a04", "#64748b"];
  const fmt = (n) => Number(n).toLocaleString("en", { maximumFractionDigits: 2 });
  function svg(tag, attrs, text) {
    const e = document.createElementNS(NS, tag);
    Object.keys(attrs || {}).forEach((k) => e.setAttribute(k, String(attrs[k])));
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function points(rows) {
    return rows.map((r) => ({ label: String(r[0]), value: Number(r[1]) })).filter((p) => isFinite(p.value)).slice(0, 24);
  }

  function chartKpi(rows, cols) {
    const s = svg("svg", { viewBox: "0 0 420 90", width: "100%", role: "img" });
    s.appendChild(svg("text", { x: 210, y: 52, "text-anchor": "middle", "font-size": 40, "font-weight": 700, fill: "#14488a" },
      rows[0] && rows[0][0] !== null ? fmt(rows[0][0]) : ""));
    s.appendChild(svg("text", { x: 210, y: 78, "text-anchor": "middle", "font-size": 13, fill: "#4a5c75" }, String(cols[0] || "").slice(0, 40)));
    return s;
  }

  function chartBar(rows) {
    const pts = points(rows);
    const max = Math.max(1, ...pts.map((p) => Math.abs(p.value)));
    const rowH = 26, W = 420, labelW = 120;
    const s = svg("svg", { viewBox: `0 0 ${W} ${pts.length * rowH + 4}`, width: "100%", role: "img" });
    pts.forEach((p, i) => {
      const y = i * rowH + 2, w = Math.max(2, (Math.abs(p.value) / max) * (W - labelW - 70));
      s.appendChild(svg("text", { x: labelW - 6, y: y + 16, "text-anchor": "end", "font-size": 11, fill: "#13233a" }, p.label.slice(0, 18)));
      s.appendChild(svg("rect", { x: labelW, y: y + 3, width: w, height: rowH - 8, rx: 3, fill: COLORS[0] }));
      s.appendChild(svg("text", { x: labelW + w + 5, y: y + 16, "font-size": 11, fill: "#13233a" }, fmt(p.value)));
    });
    return s;
  }

  function chartLine(rows) {
    const pts = points(rows);
    const W = 420, H = 170, pad = 28;
    const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: "100%", role: "img" });
    if (pts.length < 2) return chartBar(rows);
    const vs = pts.map((p) => p.value), lo = Math.min(...vs), hi = Math.max(...vs), span = hi - lo || 1;
    const x = (i) => pad + (i * (W - 2 * pad)) / (pts.length - 1);
    const y = (v) => H - pad - ((v - lo) / span) * (H - 2 * pad);
    s.appendChild(svg("line", { x1: pad, y1: H - pad, x2: W - pad, y2: H - pad, stroke: "#c9d4e2" }));
    s.appendChild(svg("polyline", { points: pts.map((p, i) => x(i) + "," + y(p.value)).join(" "), fill: "none", stroke: COLORS[0], "stroke-width": 2.5 }));
    pts.forEach((p, i) => s.appendChild(svg("circle", { cx: x(i), cy: y(p.value), r: 3, fill: COLORS[0] })));
    s.appendChild(svg("text", { x: pad, y: H - 8, "font-size": 10, fill: "#4a5c75" }, pts[0].label.slice(0, 12)));
    s.appendChild(svg("text", { x: W - pad, y: H - 8, "font-size": 10, "text-anchor": "end", fill: "#4a5c75" }, pts[pts.length - 1].label.slice(0, 12)));
    s.appendChild(svg("text", { x: pad, y: 12, "font-size": 10, fill: "#4a5c75" }, fmt(hi)));
    s.appendChild(svg("text", { x: pad, y: H - pad - 4, "font-size": 10, fill: "#4a5c75" }, fmt(lo)));
    return s;
  }

  function chartPie(rows) {
    const pts = points(rows).filter((p) => p.value > 0).slice(0, 8);
    const total = pts.reduce((a, p) => a + p.value, 0) || 1;
    const R = 62, cx = 70, cy = 70;
    const s = svg("svg", { viewBox: `0 0 ${cx * 2 + 250} ${Math.max(cy * 2, pts.length * 20 + 10)}`, width: "100%", role: "img" });
    let a0 = -Math.PI / 2;
    pts.forEach((p, i) => {
      const a1 = a0 + (p.value / total) * 2 * Math.PI;
      if (pts.length === 1) s.appendChild(svg("circle", { cx, cy, r: R, fill: COLORS[0] }));
      else {
        const large = a1 - a0 > Math.PI ? 1 : 0;
        const d = `M${cx},${cy} L${cx + R * Math.cos(a0)},${cy + R * Math.sin(a0)} A${R},${R} 0 ${large} 1 ${cx + R * Math.cos(a1)},${cy + R * Math.sin(a1)} Z`;
        s.appendChild(svg("path", { d, fill: COLORS[i % COLORS.length], stroke: "#fff", "stroke-width": 1 }));
      }
      s.appendChild(svg("rect", { x: cx * 2 + 14, y: i * 20 + 6, width: 11, height: 11, rx: 2, fill: COLORS[i % COLORS.length] }));
      s.appendChild(svg("text", { x: cx * 2 + 32, y: i * 20 + 16, "font-size": 11, fill: "#13233a" },
        p.label.slice(0, 20) + " · " + Math.round((p.value / total) * 100) + "%"));
      a0 = a1;
    });
    return s;
  }

  function saveBlob(blob, name) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }

  // One picture of the whole dashboard, built here from the drawn charts (nothing is uploaded anywhere).
  function composeSvg(items) {
    const cols = items.length === 1 ? 1 : 2, cardW = 440, gap = 12, inner = cardW - 24;
    const rowsH = [];
    const cells = items.map((it, i) => {
      const vb = (it.chart.getAttribute("viewBox") || "0 0 420 170").split(" ").map(Number);
      const ch = Math.round((inner * vb[3]) / vb[2]);
      return { it, ch, h: 40 + ch + 12, r: Math.floor(i / cols), c: i % cols };
    });
    cells.forEach((k) => { rowsH[k.r] = Math.max(rowsH[k.r] || 0, k.h); });
    const W = gap + cols * (cardW + gap);
    const offY = rowsH.map((_, r) => gap + rowsH.slice(0, r).reduce((a, h) => a + h + gap, 0));
    const H = gap + rowsH.reduce((a, h) => a + h + gap, 0);
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, "font-family": "system-ui,Segoe UI,Arial,sans-serif" });
    root.appendChild(svg("rect", { x: 0, y: 0, width: W, height: H, fill: "#f3f6fb" }));
    cells.forEach((k) => {
      const x = gap + k.c * (cardW + gap), y = offY[k.r];
      root.appendChild(svg("rect", { x, y, width: cardW, height: rowsH[k.r], rx: 10, fill: "#fff", stroke: "#c9d4e2" }));
      root.appendChild(svg("text", { x: x + cardW - 12, y: y + 24, "text-anchor": "end", "font-size": 14, "font-weight": 700, fill: "#13233a" }, k.it.title.slice(0, 60)));
      const ch = k.it.chart.cloneNode(true);
      ["x", "y", "width", "height"].forEach((a) => ch.removeAttribute(a));
      ch.setAttribute("x", x + 12); ch.setAttribute("y", y + 36);
      ch.setAttribute("width", inner); ch.setAttribute("height", k.ch);
      root.appendChild(ch);
    });
    return { root, W, H };
  }

  function downloadDashboard(items, kind) {
    const { root, W, H } = composeSvg(items);
    const xml = new XMLSerializer().serializeToString(root);
    if (kind === "svg") { saveBlob(new Blob([xml], { type: "image/svg+xml" }), "dashboard.svg"); return; }
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = W * 2; canvas.height = H * 2;
      const g = canvas.getContext("2d");
      g.scale(2, 2);
      g.drawImage(img, 0, 0, W, H);
      canvas.toBlob((b) => { if (b) saveBlob(b, "dashboard.png"); }, "image/png");
    };
    img.onerror = () => { $("status").textContent = T.fail + "png"; };
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(xml);
  }

  function showDashboard(data) {
    const res = $("result");
    res.textContent = "";
    const items = [];
    const grid = document.createElement("div");
    grid.style.cssText = "display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px";
    (data.panels || []).forEach((p) => {
      const card = document.createElement("div");
      card.style.cssText = "border:1px solid #c9d4e2;border-radius:10px;padding:10px 12px;background:#fff";
      const h = document.createElement("div");
      h.style.cssText = "font-weight:650;margin-bottom:6px";
      h.textContent = p.title || "";
      card.appendChild(h);
      if (p.rows && p.rows.length) {
        const draw = { kpi: chartKpi, bar: chartBar, line: chartLine, pie: chartPie }[p.chart] || chartBar;
        try {
          const ch = draw(p.rows, p.columns || []);
          card.appendChild(ch);
          items.push({ title: p.title || "", chart: ch });
        } catch (e) { card.appendChild(box("err", T.fail + "chart")); }
      } else card.appendChild(box("warn", T.noPanel));
      (p.notices || []).forEach((n) => card.appendChild(box("warn", n)));
      grid.appendChild(card);
    });
    res.appendChild(grid);
    if (items.length) {
      [["png", T.dlPng], ["svg", T.dlSvg]].forEach(([kind, label]) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = label;
        b.style.marginInlineEnd = "8px";
        b.addEventListener("click", () => downloadDashboard(items, kind));
        res.appendChild(b);
      });
    }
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
      const data = await send({ type: "govshield.dataAsk", b64, name: file.name, question, lang: $("lang").value, minGroup: $("mingroup").value });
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

  $("audit").addEventListener("click", async () => {
    const box = $("auditbox"), note = $("auditnote");
    try {
      const d = await send({ type: "govshield.dataAudit" });
      if (!d || !d.found) { box.textContent = T.noAudit; }
      else {
        let user = d.user || "";
        try { user = JSON.stringify(JSON.parse(user), null, 2); } catch (e) { /* show as is */ }
        box.textContent = d.time + " · " + d.provider + " · " + d.model + "\n\n--- sent as the question ---\n" + user
          + "\n\n--- fixed instructions ---\n" + (d.system || "");
      }
      box.hidden = false;
      note.hidden = false;
    } catch (e) {
      box.hidden = false;
      box.textContent = T.fail + e.message;
    }
  });

  refreshStatus();
})();
