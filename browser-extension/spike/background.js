// GovShield spike: the only place that talks to the local GovShield service, and
// the only place that remembers tokens across requests.
//
// It runs as the extension's service worker, so the request carries the extension
// origin: the page's CSP does not apply, no CORS headers are needed, and with the
// host permission in the manifest Chrome's Local Network Access check does not
// gate it either. The endpoint and the token never reach the page.
//
// The service masks every text part of one chat request in a single call and
// returns one token map. That map is remembered here, per conversation, in
// chrome.storage.session: the worker is killed when idle and the page reloads,
// but the stored conversation the page re-renders from holds tokens from earlier
// requests, so the map has to outlive both. It is dropped when the browser closes.

const SERVICE_URL = "http://127.0.0.1:8000/api/v1/protect/text";
const SERVICE_TOKEN = "dev-local-token"; // must match GOVSHIELD_TOKEN when the service starts
const TIMEOUT_MS = 5000;

const MAP_KEY = "gs.maps";
const UNASSIGNED = "__unassigned"; // masks made before the conversation id is known
const MAX_TOKENS = 4000;           // across all conversations in the session
const MAX_CONVERSATIONS = 40;

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg) return;
  if (msg.type === "govshield.mask" && Array.isArray(msg.texts)) {
    maskTexts(msg.texts, typeof msg.conversationId === "string" ? msg.conversationId : "").then(
      (result) => sendResponse({ result }),
      (err) => sendResponse({ error: String((err && err.message) || err) })
    );
    return true; // keep the channel open for the async reply
  }
  if (msg.type === "govshield.stats") {
    stats().then(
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

async function maskTexts(texts, conversationId) {
  const clean = texts.map((t) => (typeof t === "string" ? t : String(t)));
  const body = {
    session_id: "ext-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10),
    texts: clean,
    include_mapping: true
  };

  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
  let res;
  try {
    res = await fetch(SERVICE_URL, {
      method: "POST",
      headers: { "content-type": "application/json", "x-govshield-token": SERVICE_TOKEN },
      body: JSON.stringify(body),
      signal: ctrl.signal
    });
  } catch (e) {
    const why = e && e.name === "AbortError" ? "timed out after " + TIMEOUT_MS + " ms" : "is not reachable";
    throw new Error("the local GovShield service at " + SERVICE_URL + " " + why);
  } finally {
    clearTimeout(timer);
  }

  if (res.status === 401) throw new Error("the local GovShield service rejected the token (check GOVSHIELD_TOKEN and SERVICE_TOKEN)");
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
