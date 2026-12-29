// Table assistant page: a chat about one table. It only talks to background.js (which holds the service token).
// Nothing from an answer is ever turned into HTML: everything is written with textContent.
(function () {
  const $ = (id) => document.getElementById(id);
  if (/[?&]embed=1\b/.test(location.search)) {
    document.body.classList.add("embed");
    try { window.parent.postMessage({ govshieldAgent: "ready" }, "*"); } catch (e) { /* standalone */ }
  }
  const MAX_BYTES = 5 * 1024 * 1024;
  const T = {
    maxFiles: "أقصى حاجة 3 ملفات إضافية.", addedFile: "اتضاف الملف: ", addedHint: "اطلبي الدمج بعمود مشترك، مثلاً: «ادمجي الملفين على الرقم الوظيفي».",
    tooBig: "الجدول أكبر من 5 ميجا. جرّبي ملف أصغر.", badType: "الملف لازم يكون CSV أو Excel.",
    working: "بحلّل جدولك...", still: "لسه بشتغل، الطلبات الكبيرة بتاخد شوية...",
    fail: "تعذّر التنفيذ: ", noRows: "مفيش نتيجة ظاهرة للطلب ده.", noPanel: "مفيش بيانات ظاهرة في الرسم ده.",
    dlPng: "تنزيل (PNG)", dlSvg: "تنزيل (SVG)", download: "تنزيل الجدول (CSV)", saveAs: "حمّلي النتيجة:", pdfName: "PDF (طباعة)", rows: " صف", cut: "اتعرض أول 1000 صف بس.",
    how: "إزاي اتعمل ده؟", steps: "الخطوات", code: "الكود اللي اتنفّذ على جهازك", showTable: "عرض الجدول",
    keyNeed: "عشان أشتغل محتاج مفتاح خدمة الذكاء الاصطناعي، مرة واحدة بس على الجهاز ده.", keySave: "حفظ المفتاح",
    keyBad: "المفتاح مش بالشكل الصح.", keyOk: "اتحفظ المفتاح. اكتبي سؤالك تاني.", noAudit: "لسه ما اتبعتش أي طلب للنموذج.",
    first: "الجدول جاهز. اسألي أي حاجة عنه 👇",
    fromChat: "لقطت الجدول اللي حطيتيه في الشات، وفيه بيانات حساسة. الشات أخد نسخة مقنّعة بس، وأنا شغّال على الأصلي هنا على جهازك. اسألي 👇"
  };
  const CHIPS_FIRST = ["لخّصي لي الجدول", "اعملي داشبورد", "أعلى 10 صفوف", "فيه قيم ناقصة؟"];
  const CHIPS_NEXT = ["اعرضيها كرسم بياني", "رتّبيها من الأكبر للأصغر", "اعملي داشبورد", "ضيفي عمود نسبة مئوية"];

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

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function fill(parent, rows, head) {
    const table = el("table");
    const thead = el("thead"), hr = el("tr");
    head.forEach((h) => hr.appendChild(el("th", "", String(h))));
    thead.appendChild(hr);
    table.appendChild(thead);
    const tbody = el("tbody");
    rows.forEach((r) => {
      const tr = el("tr");
      r.forEach((c) => tr.appendChild(el("td", "", c === null ? "" : String(c))));
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    parent.appendChild(table);
  }

  function box(kind, text) {
    return el("div", "meta", text);
  }

  // ---- dashboard: every chart is drawn here from the protected rows; text only goes in as textContent.
  const NS = "http://www.w3.org/2000/svg";
  const BASE_COLORS = ["#2563eb", "#f97316", "#16a34a", "#9333ea", "#dc2626", "#0891b2", "#ca8a04", "#64748b"];
  const ICONS = { money: "\u{1F4B0}", people: "\u{1F465}", chart: "\u{1F4CA}", cart: "\u{1F6D2}", calendar: "\u{1F4C5}", place: "\u{1F4CD}",
    star: "\u2B50", warning: "\u26A0\uFE0F", time: "\u23F1\uFE0F", building: "\u{1F3E2}", percent: "\uFF05", trophy: "\u{1F3C6}",
    health: "\u{1F3E5}", school: "\u{1F393}", box: "\u{1F4E6}", up: "\u{1F4C8}", down: "\u{1F4C9}", target: "\u{1F3AF}",
    phone: "\u{1F4DE}", mail: "\u2709\uFE0F" };
  const THEMES = {
    light: { dark: false, text: "#13233a", muted: "#4a5c75", kpi: "#14488a", axis: "#c9d4e2", card: "#fbfcff", cardLine: "#dbe3ee",
      canvas: "#f3f6fb", btnBg: "#ffffff", btnText: "#16488d", tipBg: "#13233a", tipText: "#ffffff", sliceLine: "#ffffff" },
    dark: { dark: true, text: "#e6edf7", muted: "#9fb0c8", kpi: "#7db4ff", axis: "#3a4b66", card: "#0f1b2d", cardLine: "#26364f",
      canvas: "#0b1424", btnBg: "#16263d", btnText: "#bcd6ff", tipBg: "#e6edf7", tipText: "#0b1424", sliceLine: "#0f1b2d" },
  };
  const HEX = /^#[0-9a-fA-F]{6}$/;
  // Colours the drawing code reads. showDashboard sets both for the dashboard it is drawing (a redraw sets them again).
  let TH = THEMES.light;
  let COLORS = BASE_COLORS;
  // The look the model asked for. Only a theme name, #rrggbb colours, a true/false and 1-3 are accepted here.
  function resolveStyle(raw) {
    const s = raw && typeof raw === "object" ? raw : {};
    const th = Object.assign({}, s.theme === "dark" ? THEMES.dark : THEMES.light);
    if (typeof s.background === "string" && HEX.test(s.background)) th.canvas = s.background;
    let colors = Array.isArray(s.colors) ? s.colors.filter((c) => typeof c === "string" && HEX.test(c)).slice(0, 8) : [];
    if (!colors.length) colors = BASE_COLORS.slice();
    if (typeof s.accent === "string" && HEX.test(s.accent)) colors = [s.accent].concat(colors.filter((c) => c !== s.accent));
    const cols = Number.isInteger(s.columns) && s.columns >= 1 && s.columns <= 3 ? s.columns : 0;
    return { th, colors, columns: cols, custom: !!(s.theme || s.background || s.colors || s.accent) };
  }
  const fmt = (n) => Number(n).toLocaleString("en", { maximumFractionDigits: 2 });
  function svg(tag, attrs, text) {
    const e = document.createElementNS(NS, tag);
    Object.keys(attrs || {}).forEach((k) => e.setAttribute(k, String(attrs[k])));
    if (tag === "svg") e.setAttribute("direction", "ltr");          // geometry is left-to-right even in an RTL page
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function points(rows) {
    return rows.map((r) => ({ label: String(r[0]), value: Number(r[1]) })).filter((p) => isFinite(p.value)).slice(0, 24);
  }

  function chartKpi(rows, cols) {
    const s = svg("svg", { viewBox: "0 0 420 90", width: "100%", role: "img" });
    s.appendChild(svg("text", { x: 210, y: 52, "text-anchor": "middle", "font-size": 40, "font-weight": 700, fill: TH.kpi },
      rows[0] && rows[0][0] !== null ? fmt(rows[0][0]) : ""));
    s.appendChild(svg("text", { x: 210, y: 78, "text-anchor": "middle", "font-size": 13, fill: TH.muted }, String(cols[0] || "").slice(0, 40)));
    return s;
  }

  function chartBar(rows) {
    const pts = points(rows);
    const max = Math.max(1, ...pts.map((p) => Math.abs(p.value)));
    const rowH = 26, W = 420, labelW = 120;
    const s = svg("svg", { viewBox: `0 0 ${W} ${pts.length * rowH + 4}`, width: "100%", role: "img" });
    pts.forEach((p, i) => {
      const y = i * rowH + 2, w = Math.max(2, (Math.abs(p.value) / max) * (W - labelW - 70));
      s.appendChild(svg("text", { x: labelW - 6, y: y + 16, "text-anchor": "end", "font-size": 11, fill: TH.text }, p.label.slice(0, 18)));
      s.appendChild(svg("rect", { x: labelW, y: y + 3, width: w, height: rowH - 8, rx: 3, fill: COLORS[0], "data-l": p.label, "data-v": p.value, style: "cursor:pointer" }));
      s.appendChild(svg("text", { x: labelW + w + 5, y: y + 16, "font-size": 11, fill: TH.text }, fmt(p.value)));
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
    s.appendChild(svg("line", { x1: pad, y1: H - pad, x2: W - pad, y2: H - pad, stroke: TH.axis }));
    s.appendChild(svg("polyline", { points: pts.map((p, i) => x(i) + "," + y(p.value)).join(" "), fill: "none", stroke: COLORS[0], "stroke-width": 2.5 }));
    pts.forEach((p, i) => s.appendChild(svg("circle", { cx: x(i), cy: y(p.value), r: 5, fill: COLORS[0], "data-l": p.label, "data-v": p.value, style: "cursor:pointer" })));
    s.appendChild(svg("text", { x: pad, y: H - 8, "font-size": 10, fill: TH.muted }, pts[0].label.slice(0, 12)));
    s.appendChild(svg("text", { x: W - pad, y: H - 8, "font-size": 10, "text-anchor": "end", fill: TH.muted }, pts[pts.length - 1].label.slice(0, 12)));
    s.appendChild(svg("text", { x: pad, y: 12, "font-size": 10, fill: TH.muted }, fmt(hi)));
    s.appendChild(svg("text", { x: pad, y: H - pad - 4, "font-size": 10, fill: TH.muted }, fmt(lo)));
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
      if (pts.length === 1) s.appendChild(svg("circle", { cx, cy, r: R, fill: COLORS[0], "data-l": p.label, "data-v": p.value, style: "cursor:pointer" }));
      else {
        const large = a1 - a0 > Math.PI ? 1 : 0;
        const d = `M${cx},${cy} L${cx + R * Math.cos(a0)},${cy + R * Math.sin(a0)} A${R},${R} 0 ${large} 1 ${cx + R * Math.cos(a1)},${cy + R * Math.sin(a1)} Z`;
        s.appendChild(svg("path", { d, fill: COLORS[i % COLORS.length], stroke: TH.sliceLine, "stroke-width": 1, "data-l": p.label, "data-v": p.value, style: "cursor:pointer" }));
      }
      s.appendChild(svg("rect", { x: cx * 2 + 14, y: i * 20 + 6, width: 11, height: 11, rx: 2, fill: COLORS[i % COLORS.length] }));
      s.appendChild(svg("text", { x: cx * 2 + 32, y: i * 20 + 16, "font-size": 11, fill: TH.text },
        p.label.slice(0, 20) + "  \u2066" + Math.round((p.value / total) * 100) + "%\u2069"));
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
    const sty = items.sty || resolveStyle(null);
    const cols = items.length === 1 ? 1 : Math.min(2, sty.columns || 2), cardW = 440, gap = 12, inner = cardW - 24;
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
    root.appendChild(svg("rect", { x: 0, y: 0, width: W, height: H, fill: sty.th.canvas }));
    cells.forEach((k) => {
      const x = gap + k.c * (cardW + gap), y = offY[k.r];
      root.appendChild(svg("rect", { x, y, width: cardW, height: rowsH[k.r], rx: 10, fill: sty.th.card, stroke: sty.th.cardLine }));
      root.appendChild(svg("text", { x: x + cardW - 12, y: y + 24, "text-anchor": "end", "font-size": 14, "font-weight": 700, fill: sty.th.text }, ((k.it.icon ? k.it.icon + " " : "") + k.it.title).slice(0, 60)));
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
    img.onerror = () => { try { console.warn("png export failed"); } catch (e) { /* ignore */ } };
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(xml);
  }

  function showDashboard(data, into) {
    const res = into;
    const items = [];
    const sty = resolveStyle(data.style);
    items.sty = sty;
    const grid = document.createElement("div");
    const gcols = sty.columns ? "repeat(" + sty.columns + ",1fr)" : "repeat(auto-fit,minmax(280px,1fr))";
    grid.style.cssText = "display:grid;grid-template-columns:" + gcols + ";gap:12px" +
      (sty.custom ? ";background:" + sty.th.canvas + ";padding:10px;border-radius:14px" : "");
    (data.panels || []).forEach((p) => {
      const card = document.createElement("div");
      card.style.cssText = "border:1px solid " + sty.th.cardLine + ";border-radius:12px;padding:10px 12px;background:" + sty.th.card + ";color:" + sty.th.text;
      const h = document.createElement("div");
      h.style.cssText = "font-weight:650;margin-bottom:6px;font-size:.92rem";
      const icon = ICONS[p.icon] || "";
      h.textContent = (icon ? icon + " " : "") + (p.title || "");
      card.appendChild(h);
      if (p.rows && p.rows.length) {
        const DRAW = { kpi: chartKpi, bar: chartBar, line: chartLine, pie: chartPie };
        const st = { type: DRAW[p.chart] ? p.chart : "bar", sort: 0, sel: null };
        const item = { title: p.title || "", icon: icon, chart: null };
        const colorsHere = (typeof p.color === "string" && HEX.test(p.color)) ? [p.color].concat(sty.colors.filter((c) => c !== p.color)) : sty.colors;
        const bar = document.createElement("div");
        bar.style.cssText = "display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px";
        const holder = document.createElement("div");
        holder.style.position = "relative";
        const tip = document.createElement("div");
        tip.style.cssText = "position:absolute;pointer-events:none;background:" + sty.th.tipBg + ";color:" + sty.th.tipText + ";font-size:12px;padding:4px 8px;border-radius:6px;display:none;white-space:nowrap;z-index:5";
        const rowsNow = () => {
          const r = p.rows.slice();
          if (st.sort) r.sort((x, y) => st.sort * (Number(x[1]) - Number(y[1])));
          return r;
        };
        const redraw = () => {
          holder.querySelectorAll("svg").forEach((n) => n.remove());
          const rows = rowsNow();
          let ch;
          TH = sty.th; COLORS = colorsHere;
          try { ch = DRAW[st.type](rows, p.columns || []); } catch (e) { ch = svg("svg", { viewBox: "0 0 10 10" }); }
          holder.insertBefore(ch, tip);
          item.chart = ch;
          const total = rows.reduce((a, r) => a + (Number(r[1]) > 0 ? Number(r[1]) : 0), 0) || 1;
          const marks = Array.from(ch.querySelectorAll("[data-l]"));
          marks.forEach((m) => {
            if (st.sel !== null) m.setAttribute("opacity", m.getAttribute("data-l") === st.sel ? "1" : "0.3");
            m.addEventListener("mousemove", (ev) => {
              const box0 = holder.getBoundingClientRect();
              const v = Number(m.getAttribute("data-v"));
              tip.textContent = m.getAttribute("data-l") + ": " + fmt(v) + (st.type === "pie" ? " (" + Math.round((v / total) * 100) + "%)" : "");
              tip.style.display = "block";
              tip.style.left = Math.max(0, ev.clientX - box0.left + 10) + "px";
              tip.style.top = Math.max(0, ev.clientY - box0.top - 28) + "px";
            });
            m.addEventListener("mouseleave", () => { tip.style.display = "none"; });
            m.addEventListener("click", () => {
              st.sel = st.sel === m.getAttribute("data-l") ? null : m.getAttribute("data-l");
              redraw();
            });
          });
        };
        const mk = (label, fn) => {
          const b2 = document.createElement("button");
          b2.type = "button";
          b2.textContent = label;
          b2.style.cssText = "padding:2px 10px;font-size:12px;border:1px solid " + sty.th.cardLine + ";background:" + sty.th.btnBg + ";color:" + sty.th.btnText + ";border-radius:8px";
          b2.addEventListener("click", fn);
          bar.appendChild(b2);
        };
        if (st.type !== "kpi" && p.rows.length > 1) {
          [["أعمدة", "bar"], ["خط", "line"], ["دائرة", "pie"]].forEach(([l, t]) => mk(l, () => { st.type = t; st.sel = null; redraw(); }));
          mk("ترتيب ↓", () => { st.sort = -1; redraw(); });
          mk("ترتيب ↑", () => { st.sort = 1; redraw(); });
          mk("الأصلي", () => { st.sort = 0; st.sel = null; redraw(); });
        }
        if (bar.childNodes.length) card.appendChild(bar);
        holder.appendChild(tip);
        card.appendChild(holder);
        redraw();
        items.push(item);
      } else card.appendChild(box("warn", T.noPanel));
      (p.notices || []).forEach((n) => card.appendChild(box("warn", n)));
      grid.appendChild(card);
    });
    res.appendChild(grid);
    if (items.length) {
      const bar = el("div", "actions");
      [["png", T.dlPng], ["svg", T.dlSvg]].forEach(([kind, label]) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = label;
        b.addEventListener("click", () => downloadDashboard(items, kind));
        bar.appendChild(b);
      });
      res.appendChild(bar);
    }
  }


  // ---------------------------------------------------------------- the chat
  const state = { file: null, b64: "", sid: "", busy: false, turns: 0, extra: [] };
  const thread = $("thread");

  function scrollDown() { thread.scrollTop = thread.scrollHeight; }
  function newId() {
    try { return crypto.randomUUID(); } catch (e) { return String(Math.random()).slice(2) + String(Date.now()); }
  }
  function sizeText(n) { return n < 1024 * 1024 ? Math.max(1, Math.round(n / 1024)) + " KB" : (n / 1024 / 1024).toFixed(1) + " MB"; }

  function setChips(list) {
    const c = $("chips");
    c.textContent = "";
    list.forEach((t) => {
      const b = el("button", "", t);
      b.type = "button";
      b.addEventListener("click", () => { $("question").value = t; sendQuestion(); });
      c.appendChild(b);
    });
  }

  async function setFile(f, fromChat) {
    if (!f) return;
    if (!/\.(csv|xlsx|txt)$/i.test(f.name)) { alert(T.badType); return; }
    if (f.size > MAX_BYTES) { alert(T.tooBig); return; }
    state.file = f;
    state.extra = [];
    renderExtras();
    state.b64 = toBase64(await f.arrayBuffer());
    state.sid = newId();
    state.turns = 0;
    thread.textContent = "";
    thread.appendChild(el("div", "hello", fromChat ? T.fromChat : T.first));
    $("fname").textContent = f.name;
    $("fsize").textContent = sizeText(f.size);
    $("empty").hidden = true;
    $("chat").hidden = false;
    setChips(CHIPS_FIRST);
    $("question").focus();
  }

  function renderExtras() {
    $("xnames").textContent = state.extra.length ? "+ " + state.extra.map((x) => x.name).join(" + ") : "";
  }

  async function addExtra(f) {
    if (!f || !state.file) return;
    if (!/\.(csv|xlsx)$/i.test(f.name)) { alert(T.badType); return; }
    if (f.size > MAX_BYTES) { alert(T.tooBig); return; }
    if (state.extra.length >= 3) { alert(T.maxFiles); return; }
    state.extra.push({ name: String(f.name).slice(0, 120), b64: toBase64(await f.arrayBuffer()) });
    renderExtras();
    const h = $("thread").querySelector(".hello");
    if (h) h.remove();
    thread.appendChild(el("div", "meta", T.addedFile + f.name + " — " + T.addedHint));
    scrollDown();
  }

  function resetFile() {
    state.file = null; state.b64 = ""; state.extra = []; renderExtras();
    $("file").value = "";
    $("chat").hidden = true;
    $("empty").hidden = false;
  }

  function addUser(text) {
    const h = $("thread").querySelector(".hello");
    if (h) h.remove();
    thread.appendChild(el("div", "msg user", text));
    scrollDown();
  }

  function addTyping() {
    const m = el("div", "msg bot typing");
    const dots = el("span", "dots");
    for (let i = 0; i < 3; i++) dots.appendChild(el("span"));
    const label = el("span", "", T.working);
    m.append(dots, label);
    thread.appendChild(m);
    scrollDown();
    const t = setTimeout(() => { label.textContent = T.still; }, 7000);
    return () => { clearTimeout(t); m.remove(); };
  }

  function csvLink(data) {
    try {
      const bin = atob(data.csv_b64 || "");
      if (!bin) return null;
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const a = el("a", "btn primary", T.download);
      a.href = URL.createObjectURL(new Blob([bytes], { type: "text/csv" }));
      a.download = String(data.filename || "result.csv").replace(/[^\w.\-]+/g, "_");
      return a;
    } catch (e) { return null; }
  }

  const FILE_LABELS = { xlsx: "Excel", docx: "Word", html: "HTML", csv: "CSV", json: "JSON", md: "Markdown", txt: "نص" };
  const FILE_ORDER = ["xlsx", "docx", "html", "csv", "json", "md", "txt"];

  function b64ToBytes(b64) {
    const bin = atob(b64 || "");
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return bytes;
  }

  // PDF = the html report printed by the browser (it shapes Arabic correctly). Nothing leaves this page.
  function printReport(htmlBytes) {
    const f = document.createElement("iframe");
    f.style.cssText = "position:fixed;left:-9999px;top:0;width:900px;height:1200px;border:0";
    f.srcdoc = new TextDecoder("utf-8").decode(htmlBytes);
    f.onload = () => {
      try { f.contentWindow.focus(); f.contentWindow.print(); } catch (e) { /* the user can use the HTML file */ }
      setTimeout(() => f.remove(), 60000);
    };
    document.body.appendChild(f);
  }

  function filesBar(data, holder) {
    const files = Array.isArray(data.files) ? data.files : [];
    if (!files.length) return csvLink(data) ? (() => { const a = el("div", "actions"); a.appendChild(csvLink(data)); return a; })() : null;
    const want = String(data.output || "").toLowerCase();
    const bar = el("div", "actions");
    bar.appendChild(el("span", "meta", T.saveAs));
    const byFmt = {};
    files.forEach((f) => { byFmt[f.format] = f; });
    const mk = (label, primary, onClick) => {
      const b = el("button", "btn" + (primary ? " primary" : ""), label);
      b.type = "button";
      b.addEventListener("click", onClick);
      bar.appendChild(b);
    };
    const order = want && byFmt[want] ? [want].concat(FILE_ORDER.filter((x) => x !== want)) : FILE_ORDER;
    order.forEach((fmt) => {
      const f = byFmt[fmt];
      if (!f) return;
      mk(FILE_LABELS[fmt] || fmt, fmt === want, () => {
        try { saveBlob(new Blob([b64ToBytes(f.b64)], { type: f.mime }), String(f.name).replace(/[^\w\u0600-\u06FF.\- ]+/g, "_")); } catch (e) { /* ignore */ }
      });
    });
    if (byFmt.html) mk(T.pdfName, want === "pdf", () => { try { printReport(b64ToBytes(byFmt.html.b64)); } catch (e) { /* ignore */ } });
    if (holder && data.panels && data.panels.length) {
      [[T.dlPng, "png"], [T.dlSvg, "svg"]].forEach(([label, k]) => {
        mk(label, want === k, () => {
          const btn = Array.from(holder.querySelectorAll("button")).find((x) => x.textContent === label);
          if (btn) btn.click();
        });
      });
    }
    return bar;
  }

  function addAnswer(data) {
    const m = el("div", "msg bot");
    const hasRows = data.rows && data.rows.length;
    const hasCharts = data.panels && data.panels.length;
    let holder = null;
    if (data.report) { const r = el("div", "t", String(data.report)); r.style.whiteSpace = "pre-wrap"; m.appendChild(r); }
    if (hasCharts) {
      holder = el("div");
      showDashboard({ panels: data.panels, style: data.style }, holder);
      m.appendChild(holder);
    }
    if (hasRows) {
      const wrap = el("div", "tablewrap");
      fill(wrap, data.rows, data.columns || []);
      if (hasCharts) {
        const d = el("details");
        d.appendChild(el("summary", "", T.showTable));
        d.appendChild(wrap);
        m.appendChild(d);
      } else m.appendChild(wrap);
      m.appendChild(el("div", "meta", data.rows.length + T.rows + (String((data.notices || []).join(" ")).indexOf("1000") >= 0 ? " · " + T.cut : "")));
    } else if (!hasCharts && !data.report) m.appendChild(el("div", "", T.noRows));
    const bar = filesBar(data, holder);
    if (bar) m.appendChild(bar);
    if ((data.plan && data.plan.length) || data.code) {
      const d = el("details");
      d.appendChild(el("summary", "", T.how));
      if (data.plan && data.plan.length) {
        d.appendChild(el("div", "", T.steps));
        const ol = el("ol");
        data.plan.forEach((s) => ol.appendChild(el("li", "", String(s))));
        d.appendChild(ol);
      }
      if (data.code) {
        d.appendChild(el("div", "", T.code));
        d.appendChild(el("pre", "", String(data.code)));
      }
      m.appendChild(d);
    }
    thread.appendChild(m);
    scrollDown();
  }

  function addError(data) {
    const m = el("div", "msg bot err");
    m.appendChild(el("div", "t", (data && data.message) || T.fail + "unknown"));
    if (data && data.detail) m.appendChild(el("div", "meta", String(data.detail).slice(0, 80)));
    if (data && data.code === "NO_API_KEY") m.appendChild(setupCard());
    thread.appendChild(m);
    scrollDown();
  }

  function setupCard() {
    const c = el("div", "setup");
    c.appendChild(el("div", "", T.keyNeed));
    const input = el("input");
    input.type = "password"; input.autocomplete = "off"; input.spellcheck = false; input.maxLength = 300;
    input.setAttribute("aria-label", "API key");
    const b = el("button", "btn primary", T.keySave);
    b.type = "button";
    const note = el("div", "meta");
    b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        await send({ type: "govshield.dataKey", apiKey: input.value.trim(), model: "", provider: "" });
        input.value = "";
        note.textContent = T.keyOk;
      } catch (e) { note.textContent = T.keyBad; } finally { b.disabled = false; }
    });
    c.append(input, b, note);
    return c;
  }

  async function sendQuestion() {
    const q = $("question").value.trim();
    if (!q || !state.file || state.busy) return;
    state.busy = true;
    $("send").disabled = true;
    $("question").value = "";
    autosize();
    addUser(q);
    const done = addTyping();
    try {
      const data = await send({ type: "govshield.dataAsk", b64: state.b64, name: state.file.name, question: q, lang: "ar",
                                minGroup: "5", advanced: true, session: state.sid, extra: state.extra });
      done();
      if (data && data.status === "ok") { addAnswer(data); state.turns++; setChips(CHIPS_NEXT); }
      else addError(data);
    } catch (e) {
      done();
      addError({ message: T.fail + e.message });
    } finally {
      state.busy = false;
      $("send").disabled = false;
      $("question").focus();
    }
  }

  function autosize() {
    const q = $("question");
    q.style.height = "auto";
    q.style.height = Math.min(130, q.scrollHeight) + "px";
  }

  // ---- wiring
  const drop = $("drop");
  drop.addEventListener("click", () => $("file").click());
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("file").click(); } });
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => { const f = e.dataTransfer && e.dataTransfer.files[0]; setFile(f); });
  $("file").addEventListener("change", () => setFile($("file").files[0]));
  $("change").addEventListener("click", resetFile);
  $("addfile").addEventListener("click", () => $("file2").click());
  $("file2").addEventListener("change", () => { addExtra($("file2").files[0]); $("file2").value = ""; });
  // a sensitive table attached in the chat page is handed over by the launcher
  window.addEventListener("message", (e) => {
    if (e.source === window || e.source !== window.parent) return;
    if (!/^https:\/\/(chatgpt\.com|gemini\.google\.com|claude\.ai)$/.test(e.origin)) return;
    const d = e.data && e.data.govshieldFile;
    if (!d || !(d.buf instanceof ArrayBuffer) || d.buf.byteLength > MAX_BYTES) return;
    const name = String(d.name || "table.csv").slice(0, 120);
    if (!/\.(csv|xlsx)$/i.test(name)) return;
    setFile(new File([d.buf], name), true);
  });
  $("send").addEventListener("click", sendQuestion);
  $("question").addEventListener("input", autosize);
  $("question").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendQuestion(); } });

  $("openPrivacy").addEventListener("click", () => { $("privacy").hidden = false; });
  $("closePrivacy").addEventListener("click", () => { $("privacy").hidden = true; });
  $("privacy").addEventListener("click", (e) => { if (e.target === $("privacy")) $("privacy").hidden = true; });
  $("audit").addEventListener("click", async () => {
    const out = $("auditbox");
    out.hidden = false;
    try {
      const d = await send({ type: "govshield.dataAudit" });
      if (!d || !d.found) { out.textContent = T.noAudit; return; }
      let user = d.user || "";
      try { user = JSON.stringify(JSON.parse(user), null, 2); } catch (e) { /* show as is */ }
      out.textContent = d.time + " · " + d.provider + " · " + d.model + "\n\n--- sent as the question ---\n" + user
        + "\n\n--- fixed instructions ---\n" + (d.system || "");
    } catch (e) { out.textContent = T.fail + e.message; }
  });
})();
