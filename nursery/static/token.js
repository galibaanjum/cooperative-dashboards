// One-time link pages: moves the token from the address fragment into the form and clears it from the address bar.
// The token never reaches server logs, and opening the link (as email scanners do) doesn't use it up; pressing the button does.
"use strict";
const token = new URLSearchParams(location.hash.slice(1)).get("token") || "";
document.getElementById("token").value = token;
history.replaceState(null, "", location.pathname);
if (!token) {
  document.querySelector("form").hidden = true;
  document.querySelector("main").insertAdjacentHTML("beforeend",
    '<p class="note">This link is incomplete. Open it straight from the email, or ask for a new one.</p>');
}
