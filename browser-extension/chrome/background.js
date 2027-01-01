// GovShield spike: the only place that talks to the local GovShield service, and
// the only place that remembers tokens across requests.
//
// It runs as the extension's service worker, so the request carries the extension
// origin: the page's CSP does not apply, no CORS headers are needed, and with the
// host permission in the manifest Chrome's Local Network Access check does not
// gate it either. The endpoint and the token never reach the page.
//
// Two things are masked here:
//   text  every text part of one chat request, in a single call
//   file  the raw bytes of an upload, before the browser sends them anywhere
//
// The token map is remembered per conversation, in chrome.storage.session: the
// worker is killed when idle and the page reloads, but the stored conversation the
// page re-renders from holds tokens from earlier requests, so the map has to
// outlive both. It is dropped when the browser closes.
//
// An upload usually happens before the conversation exists, so its tokens land in
// the __unassigned bucket, which every conversation map inherits.

const SERVICE_URL = "http://127.0.0.1:8000/api/v1/protect/text";
const FILE_URL = "http://127.0.0.1:8000/api/v1/protect/file";
const DEV_SERVICE_TOKEN = null; // stripped from the Windows pilot ZIP
const CONFIG_TOKEN = "gs.serviceToken";
const configPrivate = chrome.storage.local.setAccessLevel({ accessLevel: "TRUSTED_CONTEXTS" })
  .then(() => true, () => false);

const PAIR_URL = "http://127.0.0.1:8000/api/v1/pair";
const TOKEN_SHAPE = /^[A-Za-z0-9_-]{16,256}$/;

// The extension fetches the token from the service by itself (the service checks that the request comes
// from this extension). Pasting it in the options page still works and is used when pairing is not possible.
async function pairWithService() {
  try {
    const res = await fetch(PAIR_URL, { method: "POST", cache: "no-store" });
    if (!res.ok) return null;
    const data = await res.json();
    const token = data && data.token;
    if (typeof token === "string" && TOKEN_SHAPE.test(token)) {
      await chrome.storage.local.set({ [CONFIG_TOKEN]: token });
      return token;
    }
  } catch (e) { /* service not running: the caller reports it */ }
  return null;
}

async function getServiceToken() {
  if (!await configPrivate) throw new Error("GovShield could not secure its local settings. Update Chrome or ask IT.");
  const stored = (await chrome.storage.local.get(CONFIG_TOKEN))[CONFIG_TOKEN];
  if (typeof stored === "string" && stored !== "") return stored;
  const paired = await pairWithService();
  if (paired) return paired;
  if (DEV_SERVICE_TOKEN) return DEV_SERVICE_TOKEN;
  throw new Error("GovShield token missing. Start the GovShield service, or open Extension options and paste the token from its window.");
}

// Send with the token. A 401 means the service was restarted (new token): pair again and send once more.
async function fetchPaired(url, init, token) {
  const send = (t) => fetch(url, Object.assign({}, init, { headers: Object.assign({}, init.headers, { "x-govshield-token": t }) }));
  let res = await send(token);
  if (res.status === 401) {
    const fresh = await pairWithService();
    if (fresh) res = await send(fresh);
  }
  return res;
}
// Every limit here is a stop for a service that has stopped answering, not a
// budget for the work. Masking runs the NER models on the local machine, and a
// single picture runs Tesseract four times, so a slow machine needs room: a card
// measured 4.7 s here and can be several times that on an old laptop.
const TIMEOUT_MS = 90000;          // one typed message (the first one after a start loads the models)
const FILE_TIMEOUT_MS = 600000;    // a text or spreadsheet file (every distinct cell goes through the models)
const FILE_TIMEOUT_SLOW_MS = 600000; // a picture or a PDF, i.e. OCR

const MAP_KEY = "gs.maps";
const UNASSIGNED = "__unassigned"; // masks made before the conversation id is known
const MAX_TOKENS = 4000;           // across all conversations in the session
const MAX_CONVERSATIONS = 40;
const MAX_FILE_B64 = 34 * 1024 * 1024; // 25 MB of file, base64 encoded

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg) return;
  if (msg.type === "govshield.mask" && Array.isArray(msg.texts)) {
    maskTexts(msg.texts, typeof msg.conversationId === "string" ? msg.conversationId : "").then(
      (result) => sendResponse({ result }),
      (err) => sendResponse({ error: String((err && err.message) || err) })
    );
    return true; // keep the channel open for the async reply
  }
  if (msg.type === "govshield.maskFile" && typeof msg.b64 === "string") {
    maskFile(msg).then(
      (result) => sendResponse({ result }),
      (err) => sendResponse({ error: String((err && err.message) || err) })
    );
    return true;
  }
  if (msg.type === "govshield.revealState" || msg.type === "govshield.openUnlock" || msg.type === "govshield.lock") {
    // The bridge is page-reachable, so it can only ask "is it unlocked?", open the PIN window, or lock.
    // It can never unlock: only unlock.html (an extension page) holds the PIN check.
    (async () => {
      if (msg.type === "govshield.lock") { await chrome.storage.session.remove("gs.revealUntil"); return { unlocked: false }; }
      if (msg.type === "govshield.openUnlock") {
        await chrome.windows.create({ url: chrome.runtime.getURL("unlock.html"), type: "popup", width: 420, height: 340 });
        return { opened: true };
      }
      const u = (await chrome.storage.session.get("gs.revealUntil"))["gs.revealUntil"];
      return { unlocked: typeof u === "number" && u > Date.now() };
    })().then(
      (result) => sendResponse({ result }),
      (err) => sendResponse({ error: String((err && err.message) || err) })
    );
    return true;
  }
  if (msg.type === "govshield.stats") {
    stats().then(
      (result) => sendResponse({ result }),
      (err) => sendResponse({ error: String((err && err.message) || err) })
    );
    return true;
  }
  if (msg.type === "govshield.fetchFile" && typeof msg.url === "string") {
    fetchGenerated(msg.url).then(
      (result) => sendResponse({ result }),
      (err) => sendResponse({ error: String((err && err.message) || err) })
    );
    return true;
  }
  if (msg.type === "govshield.map") {
    mapFor(typeof msg.conversationId === "string" ? msg.conversationId : "").then(
      (mapping) => sendResponse({ result: { mapping } }),
      (err) => sendResponse({ error: String((err && err.message) || err) })
    );
    return true;
  }
});

// ------------------------------------------------------------------ text
async function maskTexts(texts, conversationId) {
  const clean = texts.map((t) => (typeof t === "string" ? t : String(t)));
  const body = {
    session_id: await serviceSession(),
    texts: clean,
    include_mapping: true
  };

  const serviceToken = await getServiceToken();
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
  let res;
  try {
    res = await fetchPaired(SERVICE_URL, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
      signal: ctrl.signal
    }, serviceToken);
  } catch (e) {
    const why = e && e.name === "AbortError"
      ? "did not answer within " + Math.round(TIMEOUT_MS / 1000) + " s, so this message was not sent. "
        + "Check that the service window is still running, then try again."
      : "is not reachable";
    throw new Error("the local GovShield service at " + SERVICE_URL + " " + why);
  } finally {
    clearTimeout(timer);
  }

  if (res.status === 401) throw new Error("the local GovShield service rejected the token. Paste the token from the running GovShield window into Extension options.");
  if (!res.ok) throw new Error("the local GovShield service answered HTTP " + res.status);

  let data;
  try {
    data = await res.json();
  } catch (e) {
    throw new Error("the local GovShield service returned a body that is not JSON");
  }
  if (!data || data.status !== "protected" || data.outbound_allowed === false) {
    throw new Error("the local GovShield service refused: " + ((data && data.reason) || (data && data.status) || "unknown reason"));
  }
  if (!Array.isArray(data.safe_texts) || data.safe_texts.length !== clean.length) {
    throw new Error("the local GovShield service returned " + (data.safe_texts ? data.safe_texts.length : 0)
      + " masked text(s) for " + clean.length + " part(s)");
  }
  if (!data.mapping || typeof data.mapping !== "object") {
    throw new Error("the local GovShield service returned no token map");
  }

  // Remember this request's tokens, and hand the page the whole set known for the
  // conversation: the streamed reply can echo a token from an earlier turn.
  const known = await remember(conversationId, data.mapping);

  return {
    status: "protected",
    safe_texts: data.safe_texts,
    mapping: known,
    request_tokens: Object.keys(data.mapping).length,
    detections_count: data.detections_count
  };
}

// ------------------------------------------------------------------ files
function b64ToBytes(b64) {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

// One service session for the whole browser session, for typed text and for files alike:
// the same value then gets the same token everywhere, so a question about a name typed in
// the chat finds it in an uploaded file. It lives in chrome.storage.session, so it is
// forgotten when the browser closes, and it is random, so nobody can guess it.
const SERVICE_SESSION_KEY = "gs.serviceSession";
let serviceSessionPromise = null;   // two calls at once must not make two sessions
function serviceSession() {
  if (!serviceSessionPromise) {
    serviceSessionPromise = (async () => {
      const got = await chrome.storage.session.get(SERVICE_SESSION_KEY);
      if (got[SERVICE_SESSION_KEY]) return got[SERVICE_SESSION_KEY];
      const id = "ext-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
      await chrome.storage.session.set({ [SERVICE_SESSION_KEY]: id });
      return id;
    })().catch((e) => { serviceSessionPromise = null; throw e; });
  }
  return serviceSessionPromise;
}

function timeoutForMime(mime) {
  const m = String(mime || "").toLowerCase();
  if (m.indexOf("image/") === 0 || m === "application/pdf") return FILE_TIMEOUT_SLOW_MS;
  return FILE_TIMEOUT_MS;
}

async function maskFile(msg) {
  const b64 = String(msg.b64 || "");
  if (!b64) throw new Error("there are no file bytes to mask");
  if (b64.length > MAX_FILE_B64) {
    throw new Error("the file is too large for the upload path; mask it in the app and upload the masked copy");
  }
  const bytes = b64ToBytes(b64);
  const conversationId = typeof msg.conversationId === "string" ? msg.conversationId : "";
  const mime = msg.mime || "application/octet-stream";
  const limit = timeoutForMime(mime);

  const form = new FormData();
  form.append("session_id", await serviceSession());
  form.append("mode", "token");
  form.append("site", String(msg.site || "").slice(0, 80));
  form.append("file", new Blob([bytes], { type: mime }), msg.name || "upload");

  const serviceToken = await getServiceToken();
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), limit);
  let res;
  try {
    res = await fetchPaired(FILE_URL, {
      method: "POST",
      headers: {},
      body: form,
      signal: ctrl.signal
    }, serviceToken);
  } catch (e) {
    const why = e && e.name === "AbortError"
      ? "did not answer within " + Math.round(limit / 1000) + " s, so the file was not uploaded and "
        + "nothing left the browser. Check that the service window is still running, then try again."
      : "is not reachable";
    throw new Error("the local GovShield service at " + FILE_URL + " " + why);
  } finally {
    clearTimeout(timer);
  }

  if (res.status === 401) throw new Error("the local GovShield service rejected the token. Paste the token from the running GovShield window into Extension options.");
  if (!res.ok) throw new Error("the local GovShield service answered HTTP " + res.status);

  let data;
  try {
    data = await res.json();
  } catch (e) {
    throw new Error("the local GovShield service returned a body that is not JSON");
  }
  if (!data || data.status !== "protected" || data.outbound_allowed === false) {
    throw new Error("the local GovShield service refused the file: "
      + ((data && data.reason) || (data && data.status) || "unknown reason"));
  }
  if (typeof data.bytes_b64 !== "string" || !data.bytes_b64) {
    throw new Error("the local GovShield service returned no masked file");
  }

  const conflict = await rememberChecked(conversationId, data.mapping || {});
  if (conflict) {
    throw new Error("two different values would share the token " + conflict
      + ", so the upload was stopped");
  }
  const known = await mapFor(conversationId);

  return {
    status: "protected",
    b64: data.bytes_b64,
    mapping: known,
    kind: data.kind || "",
    file_tokens: Object.keys(data.mapping || {}),
    mime_type: data.mime_type || mime,
    file_name: data.file_name || "",
    size_in: data.size_in || bytes.length,
    size_out: data.size_out || 0,
    detections_count: data.detections_count || 0,
    notes: data.notes || []
  };
}

// ------------------------------------------------------------------ storage
async function readMaps() {
  try {
    const got = await chrome.storage.session.get(MAP_KEY);
    const maps = got && got[MAP_KEY];
    return maps && typeof maps === "object" ? maps : {};
  } catch (e) {
    return {};
  }
}

async function remember(conversationId, mapping) {
  const key = conversationId || UNASSIGNED;
  const maps = await readMaps();
  const bucket = maps[key] && maps[key].tokens ? maps[key] : { tokens: {}, ts: 0 };
  Object.assign(bucket.tokens, mapping);
  bucket.ts = Date.now();
  maps[key] = bucket;
  prune(maps);
  try {
    await chrome.storage.session.set({ [MAP_KEY]: maps });
  } catch (e) {
    // Storage is a convenience; the per-request map is still returned below.
  }
  return Object.assign({}, (maps[UNASSIGNED] || {}).tokens, bucket.tokens);
}

// Same as remember, but refuses a token that already means a different value:
// a restore that puts the wrong name back is worse than a stopped upload.
async function rememberChecked(conversationId, mapping) {
  const key = conversationId || UNASSIGNED;
  const maps = await readMaps();
  const bucket = maps[key] && maps[key].tokens ? maps[key] : { tokens: {}, ts: 0 };
  const unassigned = (maps[UNASSIGNED] || {}).tokens || {};
  for (const token of Object.keys(mapping)) {
    const had = bucket.tokens[token] !== undefined ? bucket.tokens[token] : unassigned[token];
    if (had !== undefined && had !== mapping[token]) return token;
  }
  Object.assign(bucket.tokens, mapping);
  bucket.ts = Date.now();
  maps[key] = bucket;
  prune(maps);
  try {
    await chrome.storage.session.set({ [MAP_KEY]: maps });
  } catch (e) {
    // as above
  }
  return null;
}

function prune(maps) {
  const keys = Object.keys(maps);
  let total = keys.reduce((n, k) => n + Object.keys(maps[k].tokens || {}).length, 0);
  if (total <= MAX_TOKENS && keys.length <= MAX_CONVERSATIONS) return;
  keys.sort((a, b) => (maps[a].ts || 0) - (maps[b].ts || 0)); // oldest first
  while ((total > MAX_TOKENS || Object.keys(maps).length > MAX_CONVERSATIONS) && keys.length) {
    const k = keys.shift();
    total -= Object.keys(maps[k].tokens || {}).length;
    delete maps[k];
  }
}

// What the worker is holding, for GovShieldSpike.diag() in the page.
async function stats() {
  const maps = await readMaps();
  const buckets = {};
  let total = 0;
  for (const k of Object.keys(maps)) {
    const n = Object.keys((maps[k] && maps[k].tokens) || {}).length;
    buckets[k] = n;
    total += n;
  }
  return { buckets, total };
}

async function mapFor(conversationId) {
  const maps = await readMaps();
  const out = {};
  const add = (bucket) => { if (bucket && bucket.tokens) Object.assign(out, bucket.tokens); };
  add(maps[UNASSIGNED]); // first turns of any conversation
  if (conversationId) {
    add(maps[conversationId]);
  } else {
    for (const k of Object.keys(maps)) add(maps[k]); // the conversation list
  }
  return out;
}

// Clicking the toolbar icon opens the settings page, where the token from the GovShield window is pasted.
chrome.action.onClicked.addListener(() => { chrome.runtime.openOptionsPage(); });

// On a fresh install the settings page opens by itself, so the person sets the PIN (once) straight away.
chrome.runtime.onInstalled.addListener((details) => { if (details.reason === "install") chrome.runtime.openOptionsPage(); });

// A file ChatGPT generated, fetched for the page when the page itself may not read the link. Only
// https links on OpenAI's file hosts, no cookies, at most 5 MB. The bytes go straight back to the
// page that asked; nothing is sent anywhere else.
async function fetchGenerated(url) {
  let u;
  try { u = new URL(url); } catch (e) { throw new Error("not a link"); }
  if (u.protocol !== "https:" || !/(^|\.)oaiusercontent\.com$/i.test(u.hostname)) {
    throw new Error("not a file host GovShield reads from");
  }
  const res = await fetch(u.href, { credentials: "omit" });
  if (!res.ok) throw new Error("the file link answered HTTP " + res.status);
  const buf = await res.arrayBuffer();
  if (buf.byteLength > 25 * 1024 * 1024) throw new Error("the generated file is larger than 25 MB");
  const bytes = new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return { b64: btoa(bin), type: res.headers.get("content-type") || "" };
}

// ------------------------------------------------------------------ PDFs opened in the browser
// A tab that navigates to a .pdf (web or local file) is sent to our viewer, which shows the masked copy only.
chrome.webNavigation.onBeforeNavigate.addListener((d) => {
  if (d.frameId !== 0) return;
  chrome.tabs.update(d.tabId, { url: chrome.runtime.getURL("viewer.html") + "?src=" + encodeURIComponent(d.url) }).catch(() => {});
}, { url: [{ schemes: ["http", "https", "file"], pathSuffix: ".pdf" }] });

// ------------------------------------------------------------------ table assistant (agent.html only)
// A question about one table (CSV / XLSX). The rows stay on this computer: the service runs the question
// locally and only an external LLM sees column aliases, kinds and the masked question.
const DATA_BASE = "http://127.0.0.1:8000/api/v1/data/";
const DATA_TIMEOUT_MS = 150000;

// Only the extension's own agent page may use these messages. A web page (through the content scripts)
// has sender.tab set and a page URL, so it never passes.
function fromAgentPage(sender) {
  return !!(sender && sender.id === chrome.runtime.id && typeof sender.url === "string"
    && sender.url.indexOf(chrome.runtime.getURL("agent.html")) === 0);
}

async function dataCall(path, init) {
  const serviceToken = await getServiceToken();
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), DATA_TIMEOUT_MS);
  let res;
  try {
    res = await fetchPaired(DATA_BASE + path, Object.assign({}, init, { signal: ctrl.signal }), serviceToken);
  } catch (e) {
    throw new Error(e && e.name === "AbortError" ? "the local GovShield service did not answer in time"
      : "the local GovShield service is not reachable");
  } finally {
    clearTimeout(timer);
  }
  if (res.status === 401) throw new Error("the local GovShield service rejected the token");
  if (!res.ok) throw new Error("the local GovShield service answered HTTP " + res.status);
  return res.json();
}

// The launcher button on the chat sites can open the assistant in a small window of its own (used when
// a site's page policy does not let the panel show inside the chat). Nothing is passed to it.
const AGENT_HOSTS = new Set(["chatgpt.com", "gemini.google.com", "claude.ai"]);
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || msg.type !== "govshield.openAgent") return;
  let host = "";
  try { host = new URL(sender && sender.url || "").hostname; } catch (e) { /* none */ }
  if (!sender || sender.id !== chrome.runtime.id || !sender.tab || !AGENT_HOSTS.has(host)) {
    sendResponse({ error: "not allowed" });
    return;
  }
  chrome.windows.create({ url: chrome.runtime.getURL("agent.html"), type: "popup", width: 480, height: 800 },
    () => sendResponse({ result: { ok: true } }));
  return true;
});

// The launcher on a chat page asks whether a table the person just attached is sensitive. It gets a flag and
// counts back, never any content, and only the chat sites may ask.
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || msg.type !== "govshield.inspectTable") return;
  let host = "";
  try { host = new URL(sender && sender.url || "").hostname; } catch (e) { /* none */ }
  if (!sender || sender.id !== chrome.runtime.id || !sender.tab || !AGENT_HOSTS.has(host)
      || typeof msg.b64 !== "string" || !msg.b64 || msg.b64.length > MAX_FILE_B64) {
    sendResponse({ error: "not allowed" });
    return;
  }
  const form = new FormData();
  form.append("file", new Blob([b64ToBytes(msg.b64)]), typeof msg.name === "string" ? msg.name.slice(0, 120) : "table.csv");
  dataCall("inspect", { method: "POST", body: form }).then((r) => {
    sendResponse({ result: { sensitive: !!(r && r.sensitive), rows: Number(r && r.rows) || 0, columns: Number(r && r.columns) || 0 } });
  }, (e) => sendResponse({ result: { sensitive: true, unknown: true } }));   // cannot tell: treat as sensitive
  return true;
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg.type !== "string" || msg.type.indexOf("govshield.data") !== 0) return;
  if (!fromAgentPage(sender)) { sendResponse({ error: "not allowed" }); return; }
  let job;
  if (msg.type === "govshield.dataStatus") {
    job = dataCall("status", { method: "GET" });
  } else if (msg.type === "govshield.dataAudit") {
    job = dataCall("last-request", { method: "GET" });
  } else if (msg.type === "govshield.dataKey" && typeof msg.apiKey === "string") {
    job = dataCall("llm-key", {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ api_key: msg.apiKey, model: typeof msg.model === "string" ? msg.model : "",
                            provider: typeof msg.provider === "string" ? msg.provider : "" })
    });
  } else if (msg.type === "govshield.dataAsk" && typeof msg.b64 === "string" && typeof msg.question === "string") {
    if (!msg.b64 || msg.b64.length > MAX_FILE_B64) {
      sendResponse({ error: "the table is empty or too large (limit 25 MB)" });
      return;
    }
    const form = new FormData();
    form.append("file", new Blob([b64ToBytes(msg.b64)]), typeof msg.name === "string" ? msg.name : "table.csv");
    if (Array.isArray(msg.extra)) {                      // more tables to combine with the first (at most 3)
      let total = msg.b64.length;
      for (const x of msg.extra.slice(0, 3)) {
        if (!x || typeof x.b64 !== "string" || !x.b64) continue;
        total += x.b64.length;
        if (total > MAX_FILE_B64 * 2) { sendResponse({ error: "the tables are too large (limit 25 MB each)" }); return; }
        form.append("file" + (form.getAll("file2").length ? (form.getAll("file3").length ? "4" : "3") : "2"),
                    new Blob([b64ToBytes(x.b64)]), typeof x.name === "string" ? x.name : "table.csv");
      }
    }
    form.append("question", msg.question);
    form.append("lang", msg.lang === "en" ? "en" : "ar");
    if (msg.advanced === true) form.append("advanced", "true");
    if (typeof msg.session === "string") form.append("session", msg.session.slice(0, 64));
    form.append("min_group", String(Math.max(2, Math.min(50, parseInt(msg.minGroup, 10) || 5))));
    form.append("sheet", String(Number.isInteger(msg.sheet) && msg.sheet >= 0 ? msg.sheet : 0));
    job = dataCall("ask", { method: "POST", body: form });
  } else {
    return;
  }
  job.then((result) => sendResponse({ result }),
           (err) => sendResponse({ error: String((err && err.message) || err) }));
  return true;
});

// ------------------------------------------------------------------ chat code
// A chat site wrote python for a calculation on the attached table. chat-code.js sends it here, and
// the local service runs it on the real table kept in memory for this session. Only the code goes out.
const RUN_CODE_URL = "http://127.0.0.1:8000/api/v1/chat/run-code";
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || msg.type !== "govshield.runCode" || typeof msg.code !== "string") return;
  if (sender && sender.id !== chrome.runtime.id) return;
  (async () => {
    const body = { session_id: await serviceSession(), code: msg.code.slice(0, 40000) };
    const token = await getServiceToken();
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 60000);
    try {
      const res = await fetchPaired(RUN_CODE_URL, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
        signal: ctrl.signal
      }, token);
      if (!res.ok) return { ok: false, code: "SERVICE_" + res.status };
      return await res.json();
    } finally {
      clearTimeout(timer);
    }
  })().then(
    (result) => sendResponse({ result }),
    () => sendResponse({ result: { ok: false, code: "UNREACHABLE" } })
  );
  return true;
});
