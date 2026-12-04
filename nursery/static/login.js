// Sign-in form: posts the email address and shows the server's answer, which is the same whether or not it's registered.
"use strict";
document.getElementById("login").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = document.getElementById("msg");
  const r = await fetch("auth/request", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: document.getElementById("email").value }) });
  const j = await r.json().catch(() => ({}));
  msg.textContent = r.ok ? j.message : (j.detail || "Something went wrong. Try again.");
});
