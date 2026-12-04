// Team access request form: loads the nursery and role lists, then posts the request.
"use strict";
const HELP = {
  coordinator: "Runs the nursery. Can update its entry, approve team members and decide their edits.",
  co_coordinator: "Shares the coordinator's role, with the same permissions.",
  cooperator: "Grows the nursery at a location. Can suggest updates, which the coordinator or an admin approves.",
  breeder: "Submits entries to the nursery. Can suggest updates, which the coordinator or an admin approves.",
  data_contact: "Handles the nursery's data and T3 uploads. Can suggest updates, which the coordinator or an admin approves.",
};
const form = document.getElementById("request"), msg = document.getElementById("msg");
const role = document.getElementById("team_role"), help = document.getElementById("role-help");

fetch("access/options").then((r) => r.json()).then(({ nurseries, team_roles }) => {
  const nursery = document.getElementById("nursery_id");
  for (const n of nurseries) nursery.add(new Option(n.acronym ? `${n.name} (${n.acronym})` : n.name, n.id));
  for (const [value, label] of Object.entries(team_roles)) role.add(new Option(label, value));
  const wanted = new URLSearchParams(location.search).get("nursery");
  if (wanted) nursery.value = wanted;
  help.textContent = HELP[role.value] || "";
});
role.addEventListener("change", () => { help.textContent = HELP[role.value] || ""; });

const MAX_FILES = 3, MAX_BYTES = 5 * 1024 * 1024;
const picker = document.getElementById("files"), list = document.getElementById("file-list");
function fileProblem(files) {
  if (files.length > MAX_FILES) return `Attach at most ${MAX_FILES} files.`;
  const big = files.find((f) => f.size > MAX_BYTES);
  return big ? `${big.name} is larger than 5 MB.` : "";
}
picker.addEventListener("change", () => {
  const files = [...picker.files];
  list.replaceChildren(...files.map((f) => Object.assign(document.createElement("li"), { textContent: `${f.name} (${Math.ceil(f.size / 1024)} KB)` })));
  msg.textContent = fileProblem(files);
});
const asBase64 = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result.slice(reader.result.indexOf(",") + 1));
  reader.onerror = () => reject(reader.error);
  reader.readAsDataURL(file);
});

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const button = form.querySelector("button"), chosen = [...picker.files];
  const problem = fileProblem(chosen);
  if (problem) { msg.textContent = problem; return; }
  button.disabled = true;
  const fields = Object.fromEntries(new FormData(form));
  fields.files = await Promise.all(chosen.map(async (f) => ({ name: f.name, data: await asBase64(f) })));
  const r = await fetch("access/request", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(fields) });
  const j = await r.json().catch(() => ({}));
  if (r.ok) { form.hidden = true; msg.textContent = j.message; }
  else { button.disabled = false; msg.textContent = j.detail || "Something went wrong. Try again."; }
});
