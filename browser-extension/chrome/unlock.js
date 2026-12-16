const msg = document.querySelector("#msg"), form = document.querySelector("#f"), pin = document.querySelector("#pin");
(async () => {
  if (!(await GSPin.isSet())) {
    form.hidden = true;
    msg.textContent = "لسه ما اتحددش PIN. افتح إعدادات GovShield وحدده الأول.";
    const b = document.createElement("button");
    b.textContent = "افتح الإعدادات";
    b.addEventListener("click", () => { chrome.runtime.openOptionsPage(); window.close(); });
    document.body.appendChild(b);
  }
})();
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const r = await GSPin.verify(pin.value);
  pin.value = "";
  if (r.ok) { await GSPin.unlock(); window.close(); return; }
  msg.textContent = r.wait ? "محاولات كتير. استنى " + r.wait + " ثانية." : "الـPIN غلط.";
});
