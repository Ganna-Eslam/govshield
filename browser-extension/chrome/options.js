const TOKEN_KEY = "gs.serviceToken";
const form = document.querySelector("#setup");
const token = document.querySelector("#token");
const save = document.querySelector("#save");
const statusLine = document.querySelector("#status");

async function setup() {
  await chrome.storage.local.setAccessLevel({ accessLevel: "TRUSTED_CONTEXTS" });
  const saved = (await chrome.storage.local.get(TOKEN_KEY))[TOKEN_KEY];
  statusLine.textContent = saved ? "فيه كود محفوظ (الإضافة بتاخده لوحدها من GovShield). اللصق اختياري." : "مفيش كود لسه. شغّل GovShield والإضافة هتاخده لوحدها، أو الصقه هنا.";
  save.disabled = false;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const value = token.value.trim();
  if (!/^[A-Za-z0-9_-]{16,256}$/.test(value)) {
    statusLine.textContent = "الكود مش بالشكل الصح. انسخ سطر الكود بس من نافذة GovShield.";
    return;
  }
  save.disabled = true;
  try {
    await chrome.storage.local.set({ [TOKEN_KEY]: value });
    form.reset();
    statusLine.textContent = "اتحفظ الكود. ارجع لتبويب ChatGPT واضغط F5 قبل التجربة.";
  } catch {
    statusLine.textContent = "الحفظ ما تمش. جرب تاني أو كلم مسؤول الـ IT.";
  } finally {
    save.disabled = false;
  }
});

setup().catch(() => { statusLine.textContent = "مش قادر أفتح الإعدادات بأمان. حدّث Chrome أو كلم مسؤول الـ IT."; });

const pinForm = document.querySelector("#pinform"), oldPin = document.querySelector("#oldpin"), oldLabel = document.querySelector("#oldlabel");
const newPin = document.querySelector("#newpin"), pinStatus = document.querySelector("#pinstatus");
GSPin.isSet().then((set) => { oldPin.hidden = oldLabel.hidden = !set; oldPin.required = set; });
pinForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    if (await GSPin.isSet()) {
      const r = await GSPin.verify(oldPin.value);
      if (!r.ok) { pinStatus.textContent = r.wait ? "استنى " + r.wait + " ثانية." : "الـPIN الحالي غلط."; return; }
    }
    await GSPin.setPin(newPin.value);
    await GSPin.lock();
    pinForm.reset();
    pinStatus.textContent = "اتحفظ الـPIN.";
    oldPin.hidden = oldLabel.hidden = false; oldPin.required = true;
  } catch (err) { pinStatus.textContent = String((err && err.message) || err); }
});
