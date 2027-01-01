// GovShield: the PIN that guards "show the original values". Shared by options.js and unlock.js.
// Only a salted PBKDF2 hash is stored (chrome.storage.local, trusted contexts), never the PIN.
// Honest limit: this stops anyone who just sits at the computer; it is not a defence against
// someone who can open DevTools on this browser profile.
const GSPin = (() => {
  const PIN_KEY = "gs.pin", FAIL_KEY = "gs.pinFails", UNTIL_KEY = "gs.revealUntil";
  const ITER = 200000, MIN_LEN = 6, UNLOCK_MS = 10 * 60 * 1000;
  const b64 = (u8) => btoa(String.fromCharCode(...u8));
  const unb64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
  async function derive(pin, salt, iter) {
    const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(pin), "PBKDF2", false, ["deriveBits"]);
    return new Uint8Array(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: iter }, key, 256));
  }
  function same(a, b) { let d = a.length ^ b.length; for (let i = 0; i < a.length && i < b.length; i++) d |= a[i] ^ b[i]; return d === 0; }
  async function isSet() { return !!(await chrome.storage.local.get(PIN_KEY))[PIN_KEY]; }
  async function setPin(pin) {
    if (typeof pin !== "string" || pin.length < MIN_LEN) throw new Error("الـPIN لازم يكون " + MIN_LEN + " خانات على الأقل.");
    // The PIN is chosen once, when the extension is installed, and can never be changed from the extension.
    if (await isSet()) throw new Error("الـPIN اتحدد قبل كده ومينفعش يتغير.");
    const salt = crypto.getRandomValues(new Uint8Array(16));
    const hash = await derive(pin, salt, ITER);
    await chrome.storage.local.set({ [PIN_KEY]: { salt: b64(salt), hash: b64(hash), iter: ITER } });
    await chrome.storage.local.remove(FAIL_KEY);
  }
  // returns {ok:true} or {ok:false, wait:seconds|0}
  async function verify(pin) {
    const st = (await chrome.storage.local.get([PIN_KEY, FAIL_KEY]));
    const rec = st[PIN_KEY], f = st[FAIL_KEY] || { n: 0, until: 0 };
    if (!rec) return { ok: false, wait: 0, unset: true };
    const now = Date.now();
    if (f.until > now) return { ok: false, wait: Math.ceil((f.until - now) / 1000) };
    const h = await derive(String(pin || ""), unb64(rec.salt), rec.iter);
    if (same(h, unb64(rec.hash))) { await chrome.storage.local.remove(FAIL_KEY); return { ok: true }; }
    const n = f.n + 1;
    const wait = n >= 3 ? Math.min(900, 15 * 2 ** (n - 3)) : 0;   // 15 s, 30 s, 60 s ... up to 15 min
    await chrome.storage.local.set({ [FAIL_KEY]: { n, until: wait ? now + wait * 1000 : 0 } });
    return { ok: false, wait };
  }
  async function unlock() { await chrome.storage.session.set({ [UNTIL_KEY]: Date.now() + UNLOCK_MS }); }
  async function lock() { await chrome.storage.session.remove(UNTIL_KEY); }
  async function unlocked() { const u = (await chrome.storage.session.get(UNTIL_KEY))[UNTIL_KEY]; return typeof u === "number" && u > Date.now(); }
  return { isSet, setPin, verify, unlock, lock, unlocked, MIN_LEN, UNLOCK_MS };
})();
