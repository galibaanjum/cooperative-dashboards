// Dashboard front end: the directory table, nursery and person panels with inline editing, and the Changes,
// Research review and Accounts pages. On the static public site (window.STATIC_SITE) it reads saved JSON files
// instead of the API and shows the directory read-only.
"use strict";

const STATIC = !!window.STATIC_SITE;
const $ = (s, el = document) => el.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const cap = (s) => s ? s[0].toUpperCase() + s.slice(1) : s;
const uniq = (a) => [...new Set(a.filter(Boolean))];
const web = (url) => /^https?:\/\//i.test(String(url || "")) ? url : "";  // only web addresses become links
const link = (url, text) => web(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(text || url)}</a>` : "";
const mailto = (e) => `<a href="mailto:${esc(e)}">${esc(e)}</a>`;
const fmtDate = (s) => s ? new Date(s.length === 10 ? s + "T12:00:00" : s).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
const fmtVal = (v) => v == null || v === "" ? '<span class="sub">blank</span>'
  : typeof v === "object" ? esc(Object.entries(v).filter(([k]) => !k.endsWith("_id")).map(([k, x]) => `${k.replace(/_/g, " ")}: ${Array.isArray(x) ? x.join(", ") : x}`).join(" · "))
  : esc(String(v).length > 160 ? String(v).slice(0, 160) + "…" : v);

// Paths are relative so the same page works at the server root and under a GitHub Pages project path.
const api = (path) => fetch(STATIC ? path + ".json" : path).then((r) => { if (!r.ok) throw new Error(`${path}: ${r.status}`); return r.json(); });
const post = async (path, body) => {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || `Request failed (${r.status})`);
  return j;
};

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTH_OPTIONS = MONTHS.map((m, i) => [i + 1, m]);
const ROLE_KINDS = [["coordinator", "Coordinator"], ["co_coordinator", "Co-coordinator"], ["trial_coordinator", "Trial coordinator"]];
const TEAM_ROLES = { coordinator: "Coordinator", co_coordinator: "Co-coordinator", cooperator: "Cooperator", breeder: "Breeder", data_contact: "Data contact" };
const OUTCOME = { auto: "Saves right away.", notify: "Saves right away; an admin is told.", approve: "Waits for approval before it shows." };

let ME = { user: null };
let CORRECTIONS = "";  // address for "Suggest a correction" (CORRECTIONS_EMAIL); empty hides the link
let DATA = { nurseries: [], people: [] };
const state = { view: "nurseries", q: "", f: {}, sort: { key: "name", dir: 1 }, extra: new Set() };

/* ---------- directory table ---------- */

const peopleCell = (n) => n.people.map((p) => `<span class="who">${esc(p.name)}${p.role !== "Coordinator (registry)" ? `<span class="tag">${esc(p.role)}${p.period ? ", " + esc(p.period) : ""}</span>` : ""}</span>`).join("");
const mailCell = (list) => uniq(list).map((e) => `<span class="who"><a href="mailto:${esc(e)}" data-stop>${esc(e)}</a></span>`).join("");
const trials = (t) => `${t.studies} trial${t.studies === 1 ? "" : "s"}`;
const COLS = {
  nurseries: [
    { key: "name", label: "Nursery", cls: "name", sort: (n) => n.name, html: (n) => esc(n.name) },
    { key: "acronym", label: "Acronym", cls: "mono", sort: (n) => n.acronym, html: (n) => esc(n.acronym), title: "Official acronym where documented; otherwise as recorded in the registry" },
    { key: "crops", label: "Crop", sort: (n) => n.crops.join(", "), html: (n) => esc(n.crops.map(cap).join(", ")) },
    { key: "people", label: "Coordinator / contact", short: "Contact", cls: "wrap", sort: (n) => n.people.map((p) => p.name.split(" ").slice(-1)[0]).join(" "), html: peopleCell },
    { key: "institution", label: "Institution", cls: "wrap", sort: (n) => uniq(n.people.map((p) => p.institution)).join("; "), html: (n) => uniq(n.people.map((p) => p.institution)).map((i) => `<span class="who">${esc(i)}</span>`).join("") },
    { key: "email", label: "Email", sort: (n) => n.people.map((p) => p.email).filter(Boolean).join(" "), html: (n) => mailCell(n.people.map((p) => p.email)) },
    { key: "t3", label: "T3 trials", sort: (n) => n.t3.length ? n.t3[0].last : "", html: (n) => n.t3.map((t) => `<span class="who"><a href="${esc(web(t.url))}" target="_blank" rel="noopener" data-stop>${esc(trials(t))}</a>${n.t3.length > 1 ? ` <span class="sub">${esc(cap(t.crop))}</span>` : ""}</span>`).join(""), title: "Trials in the linked T3 folder" },
    { key: "t3_prefix", label: "T3 prefix", extra: true, cls: "mono", sort: (n) => n.t3_prefix, html: (n) => esc(n.t3_prefix), title: "Trial-name prefix seen in T3, kept separate from the official acronym" },
    { key: "studies", label: "T3 trial count", extra: true, cls: "mono", sort: (n) => n.t3.reduce((a, t) => a + t.studies, 0) || "", html: (n) => n.t3.length ? esc(n.t3.reduce((a, t) => a + t.studies, 0)) : "" },
    { key: "checked", label: "Next check", extra: true, sort: (n) => n.next_check, html: (n) => esc(fmtDate(n.next_check)) },
  ],
  people: [
    { key: "name", label: "Name", cls: "name", sort: (p) => p.sort_key, html: (p) => esc(p.name) },
    { key: "institution", label: "Institution", cls: "wrap", sort: (p) => p.institution, html: (p) => esc(p.institution) },
    { key: "location", label: "Location", sort: (p) => p.location, html: (p) => esc(p.location) },
    { key: "email", label: "Email", sort: (p) => p.emails[0], html: (p) => mailCell(p.emails) },
    { key: "phone", label: "Phone", sort: (p) => p.phones[0], html: (p) => p.phones.map((e) => `<span class="who">${esc(e)}</span>`).join("") },
    { key: "nurseries", label: "Nurseries", cls: "wrap", sort: (p) => p.nurseries.length || "", html: (p) => p.nurseries.filter((n) => state.f.history || !n.history).map((n) => `<span class="who">${esc(n.name)}${n.history ? '<span class="tag hist">former</span>' : ""}</span>`).join("") },
    { key: "roles", label: "Role", cls: "wrap", sort: (p) => p.roles.join(", "), html: (p) => p.roles.map((r) => `<span class="who">${esc(r)}</span>`).join("") },
  ],
};
const visibleCols = () => COLS[state.view].filter((c) => !c.extra || state.extra.has(c.key));

function filterDefs() {
  const d = DATA[state.view];
  const opts = (vals) => uniq(vals).sort((a, b) => a.localeCompare(b)).map((v) => [v, v]);
  if (state.view === "nurseries") return [
    { key: "crop", label: "Crop", options: uniq(d.flatMap((n) => n.crops)).sort().map((c) => [c, cap(c)]), test: (n, v) => n.crops.includes(v) },
    { key: "inst", label: "Institution", options: opts(d.flatMap((n) => n.people.map((p) => p.institution))), test: (n, v) => n.people.some((p) => p.institution === v) },
    { key: "has", label: "Has", options: [["contact", "Named contact"], ["nocontact", "No named contact"], ["t3", "T3 folder"], ["not3", "No T3 folder"], ["dup", "Possible duplicate"], ["due", "Due for a check"]],
      test: (n, v) => ({ contact: n.people.length > 0, nocontact: !n.people.length, t3: n.t3.length > 0, not3: !n.t3.length, dup: !!n.duplicate_group,
        due: !n.next_check || n.next_check <= new Date().toISOString().slice(0, 10) }[v]) },
  ];
  return [
    { key: "inst", label: "Institution", options: opts(d.map((p) => p.institution)), test: (p, v) => p.institution === v },
    { key: "nursery", label: "Nursery", options: opts(d.flatMap((p) => p.nurseries.map((n) => n.name))), test: (p, v) => p.nurseries.some((n) => n.name === v) },
    { key: "role", label: "Role", options: opts(d.flatMap((p) => p.roles)), test: (p, v) => p.roles.includes(v) },
  ];
}
function haystack(r) {
  if (state.view === "nurseries") return [r.name, r.original_name, r.acronym, r.t3_prefix, r.slno, ...r.crops, ...r.people.flatMap((p) => [p.name, p.institution, p.email]), r.state].join(" ").toLowerCase();
  return [r.name, r.institution, r.location, ...r.emails, ...r.phones, ...r.nurseries.map((n) => n.name), ...r.roles].join(" ").toLowerCase();
}
function renderToolbar() {
  const box = $("#filters");
  box.innerHTML = filterDefs().map((f) => `<label class="flt">${esc(f.label)} <select data-f="${f.key}"><option value="">All</option>${f.options.map(([v, l]) => `<option value="${esc(v)}"${state.f[f.key] === v ? " selected" : ""}>${esc(l)}</option>`).join("")}</select></label>`).join("")
    + (state.view === "people" ? `<label class="flt check"><input type="checkbox" data-f="history"${state.f.history ? " checked" : ""}> Include former roles</label>` : "");
  box.querySelectorAll("select").forEach((s) => s.addEventListener("change", () => { state.f[s.dataset.f] = s.value; render(); }));
  box.querySelectorAll("input[type=checkbox]").forEach((s) => s.addEventListener("change", () => { state.f[s.dataset.f] = s.checked; render(); }));
  const extras = COLS[state.view].filter((c) => c.extra);
  $("#cols").hidden = !extras.length;
  $("#colmenu").innerHTML = extras.map((c) => `<label><input type="checkbox" data-col="${c.key}"${state.extra.has(c.key) ? " checked" : ""}> ${esc(c.label)}</label>`).join("");
  $("#colmenu").querySelectorAll("input").forEach((i) => i.addEventListener("change", () => { i.checked ? state.extra.add(i.dataset.col) : state.extra.delete(i.dataset.col); render(); }));
}
function compare(a, b, col, dir) {
  const x = col.sort(a), y = col.sort(b);
  const ex = x === "" || x == null, ey = y === "" || y == null;
  if (ex || ey) return ex && ey ? 0 : ex ? 1 : -1; // blanks always last
  if (typeof x === "number" && typeof y === "number") return (x - y) * dir;
  return String(x).localeCompare(String(y), undefined, { sensitivity: "base", numeric: true }) * dir;
}
function rows() {
  const defs = filterDefs();
  const terms = state.q.toLowerCase().split(/\s+/).filter(Boolean);
  let r = DATA[state.view].filter((x) => defs.every((f) => !state.f[f.key] || f.test(x, state.f[f.key])) && terms.every((t) => haystack(x).includes(t)));
  if (state.view === "people" && !state.f.history) r = r.filter((p) => !p.nurseries.length || p.nurseries.some((n) => !n.history) || state.q);
  const col = COLS[state.view].find((c) => c.key === state.sort.key) || COLS[state.view][0];
  return r.sort((a, b) => compare(a, b, col, state.sort.dir) || compare(a, b, COLS[state.view][0], 1));
}
function render() {
  const cols = visibleCols(), data = rows();
  $("#grid thead").innerHTML = "<tr>" + cols.map((c) => {
    const s = state.sort.key === c.key ? (state.sort.dir > 0 ? "ascending" : "descending") : "none";
    return `<th scope="col" aria-sort="${s}"${c.title ? ` title="${esc(c.title)}"` : ""}><button data-sort="${c.key}">${esc(c.label)}<span class="arrow" aria-hidden="true">${s === "descending" ? "▼" : "▲"}</span></button></th>`;
  }).join("") + "</tr>";
  $("#grid tbody").innerHTML = data.map((r) => `<tr tabindex="0" data-id="${esc(r.id)}" aria-label="Open details for ${esc(r.name)}">${cols.map((c) => `<td class="${c.cls || ""}" data-label="${esc(c.short || c.label)}">${c.html(r)}</td>`).join("")}</tr>`).join("");
  const total = DATA[state.view].length;
  $("#count").textContent = `${data.length === total ? total : data.length + " of " + total} ${state.view}`;
  $("#empty").hidden = data.length > 0;
  $("#grid thead").querySelectorAll("button[data-sort]").forEach((b) => b.addEventListener("click", () => {
    state.sort = { key: b.dataset.sort, dir: state.sort.key === b.dataset.sort ? -state.sort.dir : 1 };
    render(); $(`#grid thead button[data-sort="${b.dataset.sort}"]`).focus();
  }));
}
function setView(v) {
  state.view = v; state.f = {}; state.sort = { key: "name", dir: 1 };
  document.querySelectorAll(".seg button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.view === v)));
  renderToolbar(); render();
  history.replaceState(null, "", location.pathname + (v === "people" ? "#people" : ""));
}
function renderStats(s, site) {
  const crops = Object.entries(s.crops).map(([c, n]) => `<button class="chip" data-crop="${esc(c)}">${esc(cap(c))} <span>${n}</span></button>`).join("");
  $("#stats").innerHTML = `
    <div class="stat"><strong>${s.nurseries}</strong><span>nurseries</span></div>
    <div class="stat"><strong>${s.people}</strong><span>people</span></div>
    <div class="stat"><strong>${s.t3_folders}</strong><span>linked T3 folders</span></div>
    <div class="stat crops"><span>By crop</span><div>${crops}</div></div>`;
  const updated = s.updated_at || site?.built_at;
  $("#updated").textContent = updated ? "Last updated " + new Date(updated).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" }) : "";
  $("#stats").querySelectorAll("[data-crop]").forEach((b) => b.addEventListener("click", () => {
    if (state.view !== "nurseries") setView("nurseries");
    state.f.crop = state.f.crop === b.dataset.crop ? "" : b.dataset.crop;
    renderToolbar(); render();
  }));
}

/* ---------- inline editing ---------- */
// Editable values carry a description of the change they would make. In edit mode a pencil opens a small form in
// place; saving posts one change, which the server applies or holds for approval depending on who is editing.

let CAN = {};          // what the signed-in user may change on the open panel: {"entity.field": outcome}
let CURRENT = null;    // the open panel: {kind: "nursery" | "person", id}

const editing = () => document.body.classList.contains("editing");
function ed(key, change, display, input = {}) {
  const outcome = CAN[key];
  if (!outcome || STATIC) return display;
  const spec = esc(JSON.stringify({ ...change, input, outcome }));
  const label = esc(input.label || change.field.replace(/_/g, " "));
  return `<span class="ed${display ? "" : " empty"}">${display || '<span class="sub">Not recorded</span>'}<button class="pen" data-edit="${spec}" title="Edit ${label}. ${esc(OUTCOME[outcome])}" aria-label="Edit ${label}">✎</button></span>`;
}
function act(key, change, label, confirmText) {
  const outcome = CAN[key];
  if (!outcome || STATIC) return "";
  return `<button class="link edit-only" data-change="${esc(JSON.stringify(change))}" data-confirm="${esc(confirmText || "")}" title="${esc(OUTCOME[outcome])}">${esc(label)}</button>`;
}
// Joins parts with " · ", keeping the separator before an empty editable value visible only in edit mode.
const dots = (...parts) => parts.filter(Boolean).map((h, i) => (i ? (h.startsWith('<span class="ed empty"') ? '<span class="edit-only"> · </span>' : " · ") : "") + h).join("");
function control(name, value, input) {
  const v = value ?? "";
  if (input.type === "textarea") return `<textarea name="${name}" rows="4" aria-label="${esc(input.label || name)}">${esc(v)}</textarea>`;
  if (input.type === "select") return `<select name="${name}" aria-label="${esc(input.label || name)}">${input.options.map(([o, l]) => `<option value="${esc(o)}"${String(o) === String(v) ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  return `<input name="${name}" type="${input.type || "text"}" value="${esc(v)}" placeholder="${esc(input.placeholder || input.label || "")}" aria-label="${esc(input.label || name)}"${input.required ? " required" : ""}>`;
}
function addForm(key, entity_type, summary, fields, fixed) {
  const outcome = CAN[key];
  if (!outcome || STATIC) return "";
  return `<details class="add edit-only"><summary>${esc(summary)}</summary>
    <form class="add-form" data-entity="${entity_type}" data-fixed="${esc(JSON.stringify(fixed))}" data-numbers="${fields.filter((f) => f.number).map((f) => f.name).join(",")}">
    ${fields.map((f) => control(f.name, f.value, f)).join("")}
    <input name="note" placeholder="Source or reason (optional)" aria-label="Source or reason">
    <div class="actions"><button class="primary">Add</button><span class="sub">${esc(OUTCOME[outcome])}</span></div></form></details>`;
}
function editorForm(spec) {
  return `<form class="inline-edit">${control("value", spec.old_value, spec.input)}
    <input name="note" placeholder="Source or reason (optional)" aria-label="Source or reason">
    <div class="actions"><button class="primary">Save</button><button type="button" class="ghost" data-cancel>Cancel</button>
    <span class="sub">${esc(OUTCOME[spec.outcome])}</span></div></form>`;
}
async function send(list) {
  const out = [];
  try { for (const c of list) out.push((await post("api/changes", c)).message); }
  catch (e) { out.push("Not saved: " + e.message); }
  await refresh(out.length ? uniq(out).join(" ") : "Nothing changed.");
}
async function refresh(message) {
  if (CURRENT) await (CURRENT.kind === "nursery" ? showNursery : showPerson)(CURRENT.id, true);
  const f = $("#flash"); f.textContent = message; f.hidden = !message;
  if (!$("#directory").hidden) {
    [DATA.nurseries, DATA.people] = await Promise.all([api("api/nurseries"), api("api/people")]);
    render();
  }
}
function setupEditing() {
  const body = $("#panel");
  body.addEventListener("click", (e) => {
    const pen = e.target.closest("button.pen");
    if (pen) {
      const spec = JSON.parse(pen.dataset.edit), host = pen.closest(".ed");
      host.hidden = true;
      host.insertAdjacentHTML("afterend", editorForm(spec));
      const form = host.nextElementSibling;
      form.spec = spec;
      const input = form.querySelector("[name=value]");
      input.focus();
      if (input.select) input.select();
      return;
    }
    if (e.target.closest("[data-cancel]")) {
      const form = e.target.closest("form");
      form.previousElementSibling.hidden = false;
      form.remove();
      return;
    }
    const b = e.target.closest("button[data-change]");
    if (b) {
      if (b.dataset.confirm && !confirm(b.dataset.confirm)) return;
      send([JSON.parse(b.dataset.change)]);
    }
  });
  body.addEventListener("submit", (e) => {
    const form = e.target;
    if (form.classList.contains("inline-edit")) {
      e.preventDefault();
      const s = form.spec, v = Object.fromEntries(new FormData(form));
      let value = s.input.type === "select" || s.input.number ? v.value : v.value.trim();
      if (s.input.number) value = Number(value);
      if (String(value) === String(s.old_value ?? "")) { form.previousElementSibling.hidden = false; form.remove(); return; }
      send([{ entity_type: s.entity_type, entity_id: s.entity_id, field: s.field, old_value: s.old_value, new_value: value,
        nursery_id: s.nursery_id, note: v.note, source: v.note }]);
    }
    if (form.classList.contains("add-form")) {
      e.preventDefault();
      const v = Object.fromEntries(new FormData(form)), note = v.note;
      delete v.note;
      for (const k of form.dataset.numbers.split(",").filter(Boolean)) v[k] = Number(v[k]);
      for (const k of Object.keys(v)) if (typeof v[k] === "string") v[k] = v[k].trim();
      const fixed = JSON.parse(form.dataset.fixed);
      send([{ entity_type: form.dataset.entity, field: "*create", new_value: { ...fixed, ...v }, nursery_id: fixed.nursery_id, note, source: note }]);
    }
  });
}

/* ---------- panels ---------- */

const kv = (pairs) => {
  const p = pairs.filter(([, v]) => v);
  return p.length ? `<dl class="kv">${p.map(([k, v]) => {
    const cls = v.startsWith('<span class="ed empty"') ? ' class="edit-only"' : "";
    return `<dt${cls}>${esc(k)}</dt><dd${cls}>${v}</dd>`;
  }).join("")}</dl>` : "";
};
const section = (title, body) => body ? `<section class="block"><h3>${esc(title)}</h3>${body}</section>` : "";
let lastFocus = null;
function openPanel(title, html, keepScroll) {
  const top = $("#panel").scrollTop;
  if (!$("#panel").open) lastFocus = document.activeElement;
  $("#panel-title").innerHTML = title;
  $("#panel-body").innerHTML = html;
  $("#flash").hidden = true;
  if (!$("#panel").open) { $("#panel").showModal(); $("#close").focus(); }
  if (keepScroll) $("#panel").scrollTop = top;
}
function closePanel() {
  CURRENT = null; CAN = {};
  lastFocus && lastFocus.focus();
  history.replaceState(null, "", location.pathname + (state.view === "people" ? "#people" : ""));
}

const monthSet = (a, b) => { const s = new Set(); for (let m = a, i = 0; i < 12; m = m % 12 + 1, i++) { s.add(m); if (m === b) break; } return s; };
function calendar(c) {
  const rows = [...c.events.map((e) => ({ ...e, kind: e.status })), ...c.template.map((t) => ({ ...t, kind: "template", source: `Typical ${c.planting}-planted schedule, not confirmed for this nursery` }))];
  if (!rows.length) return "";
  const head = `<div class="cal-row cal-head" aria-hidden="true"><span></span>${MONTHS.map((m) => `<span>${m[0]}</span>`).join("")}</div>`;
  const body = rows.map((r) => {
    const on = monthSet(r.month_start, r.month_end);
    return `<div class="cal-row ${r.kind}" title="${esc(r.source || "")}"><span class="cal-label">${esc(r.label)}</span>${MONTHS.map((m, i) => `<span class="cal-cell${on.has(i + 1) ? " on" : ""}"></span>`).join("")}</div>`;
  }).join("");
  return `<div class="cal" role="img" aria-label="Nursery calendar">${head}${body}</div>
    ${c.template.length ? '<p class="sub">Dashed: typical schedule for the planting season, not yet confirmed for this nursery.</p>' : ""}`;
}

function contactLines(r, nid) {
  return r.contacts.map((c) => {
    const change = { entity_type: "contact", entity_id: c.id, field: "value", old_value: c.value, nursery_id: nid };
    const shown = c.kind === "email" ? mailto(c.value) : esc(c.value);
    return `<div>${ed("contact.value", change, shown, { label: c.kind, type: c.kind === "email" ? "email" : "text" })}
      ${act("contact.value", { entity_type: "contact", entity_id: c.id, field: "active", old_value: 1, new_value: 0, nursery_id: nid }, "Remove", `Remove ${c.value}?`)}</div>`;
  }).join("") + addForm("contact.*create", "contact", "Add email or phone", [
    { name: "kind", type: "select", label: "Kind", options: [["email", "Email"], ["phone", "Phone"]] },
    { name: "value", label: "Email or phone", required: true }], { nursery_id: nid, person_id: r.person_id });
}

async function showNursery(id, keepScroll) {
  const n = await api(`api/nurseries/${encodeURIComponent(id)}`);
  CURRENT = { kind: "nursery", id }; CAN = n.can || {};
  history.replaceState(null, "", `${location.pathname}#nursery/${id}`);
  const nid = n.id, signedIn = !!ME.user;
  const nf = (field, label, input = {}) => ed(`nursery.${field}`, { entity_type: "nursery", entity_id: nid, field, old_value: n[field] ?? "" },
    field === "website_url" ? link(n[field]) : field === "planting" ? esc(cap(n[field])) : esc(n[field]), { label, ...input });
  const code = (field, label) => ed("nursery_codes.official_acronym", { entity_type: "nursery_codes", entity_id: nid, field, old_value: n[field] ?? "" }, esc(n[field]), { label });

  const byPerson = new Map();
  n.roles.filter((r) => r.display_group === "current").forEach((r) => { if (!byPerson.has(r.person_id)) byPerson.set(r.person_id, []); byPerson.get(r.person_id).push(r); });
  const appt = (r) => {
    const change = (field, old_value) => ({ entity_type: "appointment", entity_id: r.appointment_id, field, old_value, nursery_id: nid });
    const role = ed("appointment.display_group", change("role_kind", r.role_kind), esc(r.role_label), { label: "role", type: "select", options: [...ROLE_KINDS, ["report_contact", "Report contact"], ["registry", "Coordinator (registry)"]] });
    const period = ed("appointment.display_group", change("period_label", r.period_label || ""), esc(r.period_label), { label: "period", placeholder: "e.g. 2024–" });
    return `<div class="line">${dots(role, period)} ${act("appointment.display_group", { ...change("display_group", "current"), new_value: "history" }, "No longer in this role", `Mark ${r.display_name} as no longer ${r.role_label.toLowerCase()}?`)}</div>`;
  };
  const people = [...byPerson.values()].map((rs) => {
    const r = rs[0];
    return `<li class="card"><a href="#person/${esc(r.person_id)}" data-person="${esc(r.person_id)}"><strong>${esc(r.display_name)}</strong></a>
      ${r.institution ? `<div class="line">${esc(r.institution)}</div>` : ""}${rs.map(appt).join("")}${contactLines(r, nid)}</li>`;
  }).join("");
  const addPerson = addForm("appointment.*create", "appointment", "Add a coordinator or contact", [
    { name: "name", label: "Full name", required: true }, { name: "institution", label: "Institution" },
    { name: "role_kind", type: "select", label: "Role", options: ROLE_KINDS }, { name: "period_label", label: "Period, e.g. 2026–" }], { nursery_id: nid });
  const hist = n.roles.filter((r) => r.display_group === "history");

  const event = (e) => {
    const change = (field, old_value) => ({ entity_type: "event", entity_id: e.id, field, old_value, nursery_id: nid });
    const when = ed("event.month_start", change("month_start", e.month_start), MONTHS[e.month_start - 1], { label: "start month", type: "select", options: MONTH_OPTIONS, number: true })
      + (e.month_end !== e.month_start || editing() ? "–" + ed("event.month_start", change("month_end", e.month_end), MONTHS[e.month_end - 1], { label: "end month", type: "select", options: MONTH_OPTIONS, number: true }) : "");
    return `<li><strong>${esc(e.label)}</strong> · ${dots(when, ed("event.month_start", change("detail", e.detail || ""), esc(e.detail), { label: "detail" }))}
      ${act("event.month_start", { ...change("active", 1), new_value: 0 }, "Remove", `Remove ${e.label}?`)}
      ${e.source ? `<div class="sub">${esc(e.source)}</div>` : ""}</li>`;
  };
  const addEvent = addForm("event.*create", "event", "Add a date", [
    { name: "event_type", type: "select", label: "Event", options: n.calendar.event_types.map((t) => [t.id, t.label]) },
    { name: "month_start", type: "select", label: "From", options: MONTH_OPTIONS, number: true },
    { name: "month_end", type: "select", label: "To", options: MONTH_OPTIONS, number: true },
    { name: "detail", label: "Detail, e.g. Aug 15" }], { nursery_id: nid });

  const coop = (c) => {
    const cf = (field, label, display, type) => ed("cooperator.name", { entity_type: "cooperator", entity_id: c.id, field, old_value: c[field] || "", nursery_id: nid }, display, { label, type });
    return `<li class="card"><strong>${cf("name", "name", esc(c.name))}</strong>
      <div class="line">${dots(cf("institution", "institution", esc(c.institution)), cf("location", "location", esc(c.location)))}</div>
      ${c.email || CAN["cooperator.name"] ? `<div>${cf("email", "email", c.email ? mailto(c.email) : "", "email")}</div>` : ""}
      ${act("cooperator.name", { entity_type: "cooperator", entity_id: c.id, field: "active", old_value: 1, new_value: 0, nursery_id: nid }, "Remove", `Remove ${c.name}?`)}</li>`;
  };
  const addCoop = addForm("cooperator.*create", "cooperator", "Add a cooperator", [
    { name: "name", label: "Name", required: true }, { name: "institution", label: "Institution" },
    { name: "location", label: "Location (city, state)" }, { name: "email", type: "email", label: "Email" }], { nursery_id: nid });

  const t3 = n.t3.map((t) => {
    const url = ed("t3_folder.folder_url", { entity_type: "t3_folder", entity_id: `${nid}:${t.crop}:${t.folder_id}`, field: "folder_url", old_value: t.folder_url },
      link(t.folder_url, `${cap(t.crop)} folder ${t.folder_id}: ${t.folder_name}`), { label: "T3 folder link", type: "url" });
    return `<li class="card">${url}
      <div class="line">${t.parent_program ? esc(t.parent_program) + " · " : ""}${t.study_count} trial${t.study_count === 1 ? "" : "s"}${t.first_season ? ` · first ${esc(t.first_season)}, latest ${esc(t.last_season)}` : ""}</div>
      ${t.checked_at ? `<div class="sub">Checked in T3 ${esc(fmtDate(t.checked_at))}${t.identity_status === "missing_from_t3_tree" ? " · not found in the T3 folder tree" : ""}</div>` : ""}
      ${t.locations.length ? `<details><summary>${t.location_count} trial locations</summary><div class="line">${esc(t.locations.join("; "))}</div></details>` : ""}</li>`;
  }).join("");

  const verified = n.verified.last ? `Confirmed correct by the nursery team on ${esc(fmtDate(n.verified.last))} · next check ${esc(fmtDate(n.verified.next_check))}`
    : "Not yet confirmed by the nursery team";
  const confirmBtn = CAN["nursery.*verified"] && !STATIC ? `<button class="ghost" data-change="${esc(JSON.stringify({ entity_type: "nursery", entity_id: nid, field: "*verified" }))}">Confirm still correct</button>` : "";
  const pending = n.pending.length ? `<ul class="plain">${n.pending.map((p) => `<li class="card pending"><strong>${esc(changeLabel(p))}</strong><div class="line">${fmtVal(p.new_value)}</div><div class="sub">from ${esc(p.actor_role)} · ${esc(fmtDate(p.created_at))}</div></li>`).join("")}</ul>` : "";
  const join = !signedIn && !STATIC ? `<p class="sub">Work on this nursery? <a href="request-access?nursery=${encodeURIComponent(nid)}">Request team access</a> to keep its entry up to date.</p>` : "";
  const suggest = Object.keys(CAN).length ? "" : STATIC
    ? (CORRECTIONS ? `<p class="suggest sub">Something wrong or missing? <a href="mailto:${esc(CORRECTIONS)}?subject=${encodeURIComponent("Correction: " + n.display_name)}">Email a correction</a>.</p>` : "")
    : `<details class="suggest"><summary>Something wrong or missing? <span>Suggest a correction</span></summary>
      <form class="suggest-form" data-nursery="${esc(nid)}">
        <label>What should change? <textarea name="message" rows="4" required maxlength="4000"></textarea></label>
        <label>Your name <input name="name" required maxlength="200" autocomplete="name"></label>
        <label>Your email, in case we have a question <input name="email" type="email" required autocomplete="email"></label>
        <div class="actions"><button class="primary" type="submit">Send</button></div>
      </form></details>`;
  const website = nf("website_url", "website", { type: "url" });
  const reports = [
    ...(n.website_url || editing() ? [`<li>${website}</li>`] : []),
    ...n.report_links.map((r) => `<li>${link(r.url, r.title)}${r.date ? ` <span class="sub">${esc(r.date)}</span>` : ""}</li>`)];
  const none = (text) => `<p class="sub">${text}</p>`;

  openPanel(CAN["nursery.display_name"] ? nf("display_name", "name") : esc(n.display_name), [
    suggest,
    `<div class="verified">${verified} ${confirmBtn}</div>`,
    section("Waiting for approval", pending),
    `<div class="desc">${nf("description", "description", { type: "textarea" })}
      ${n.description && !n.verified.edited.description && n.description_source ? `<span class="sub">${link(n.description_source, "Source")}${n.description_date ? ", " + esc(n.description_date) : ""}</span>` : ""}</div>`,
    kv([["Official acronym", code("official_acronym", "official acronym")], ["T3 trial prefix", code("t3_prefix", "T3 trial prefix")],
        ["Registry acronym", esc(n.registry_acronym)], ["Crop", esc(n.crops.map(cap).join(", "))],
        ["Program region", nf("documented_region", "program region")],
        ["Planting", nf("planting", "planting season", { type: "select", options: [["", "Not recorded"], ["fall", "Fall"], ["spring", "Spring"]] })],
        ["Original name", n.original_name !== n.display_name ? esc(n.original_name) : ""],
        ["Also known as", n.aliases.map((a) => esc(a.value)).join("<br>")]]),
    section("People", (people ? `<ul class="plain">${people}</ul>` : '<p class="sub">No named contact yet.</p>') + addPerson),
    join,
    section("T3", t3 ? `<ul class="plain">${t3}</ul>` : none("No T3 folder is linked to this nursery yet.")),
    section("Calendar", (calendar(n.calendar) || none("No dates recorded yet.")) + (n.calendar.events.length ? `<ul class="plain events">${n.calendar.events.map(event).join("")}</ul>` : "") + addEvent),
    section("Cooperators", (n.cooperators.length ? `<ul class="plain">${n.cooperators.map(coop).join("")}</ul>` : none("None recorded yet.")) + addCoop),
    section("Possible T3 folder", (n.t3_candidates || []).length ? `<ul class="plain">${n.t3_candidates.map((t) => `<li class="card">${link(t.folder_url, `${cap(t.crop)} folder ${t.folder_id}: ${t.folder_name}`)}<div class="line">${esc(t.program)} · ${t.study_count} trials${t.first_season ? ", " + esc(t.first_season) + "–" + esc(t.last_season) : ""}</div><div class="line">${esc(t.reason)}</div></li>`).join("")}</ul>` : ""),
    section("Reports and sources", reports.length ? `<ul class="plain">${reports.join("")}</ul>` : none("None recorded yet.")),
    section("Possible duplicate", n.duplicate_group ? `<p>${esc(n.duplicate_note)}</p>` : ""),
    section("Former contacts", hist.length ? `<ul class="plain">${hist.map((r) => `<li class="card"><a href="#person/${esc(r.person_id)}" data-person="${esc(r.person_id)}"><strong>${esc(r.display_name)}</strong></a><div class="line">${esc(r.role_label)}${r.period_label ? " · " + esc(r.period_label) : ""}</div></li>`).join("")}</ul>` : ""),
    signedIn && n.verified.fields.length ? section("Where values came from", `<details><summary>${n.verified.fields.length} recorded</summary><ul class="plain">${n.verified.fields.map((f) => `<li class="line">${esc(f.field === "*verified" ? "Whole entry confirmed" : f.field.replace(/_/g, " "))} · ${esc(fmtDate(f.verified_at))} · ${esc(f.verified_by)} · ${esc(f.source)}</li>`).join("")}</ul></details>`) : "",
  ].join(""), keepScroll);
}

async function showPerson(id, keepScroll) {
  const p = await api(`api/people/${encodeURIComponent(id)}`);
  CURRENT = { kind: "person", id: p.person_id }; CAN = p.can || {};
  history.replaceState(null, "", `${location.pathname}#person/${p.person_id}`);
  const nid = p.can_nursery;
  const pf = (field, label) => ed("person.display_name", { entity_type: "person", entity_id: p.person_id, field, old_value: p[field] || "", nursery_id: nid }, esc(p[field]), { label });
  const cur = p.roles.filter((r) => r.display_group === "current"), hist = p.roles.filter((r) => r.display_group === "history");
  const nurs = (list) => `<ul class="plain">${list.map((r) => `<li class="card"><a href="#nursery/${esc(r.nursery_id)}" data-nursery="${esc(r.nursery_id)}"><strong>${esc(r.nursery_name)}</strong></a><div class="line">${esc(r.role_label)}${r.period_label ? " · " + esc(r.period_label) : ""}</div></li>`).join("")}</ul>`;
  openPanel(CAN["person.display_name"] ? pf("display_name", "name") : esc(p.display_name), [
    kv([["Institution", pf("institution", "institution")], ["Location", pf("institution_location", "location")]]),
    section("Contact", nid ? contactLines(p, nid) : p.contacts.map((c) => `<div>${c.kind === "email" ? mailto(c.value) : esc(c.value)}</div>`).join("")),
    section("Nurseries", cur.length ? nurs(cur) : ""),
    section("Former roles", hist.length ? nurs(hist) : ""),
    section("Notes", p.status_notes.length ? p.status_notes.map((s) => `<p>${esc(s.researched_value)} ${link(s.source_url, "Source")}</p>`).join("") : ""),
    p.source_records.length ? section("Registry records", `<details><summary>${p.source_records.length} workbook entries</summary><ul class="plain">${p.source_records.map((s) => `<li class="line">${esc(s.workbook)} · ${esc(s.sheet)} row ${esc(s.row)} · ${esc(s.column_name)}${s.nursery_slno ? " · No. " + esc(s.nursery_slno) : ""}<br>${esc([s.original_name, s.original_affiliation, s.original_email].filter(Boolean).join(" · "))}</li>`).join("")}</ul></details>`) : "",
  ].join(""), keepScroll);
}

function setupPanel() {
  $("#panel").addEventListener("close", closePanel);
  $("#close").addEventListener("click", () => $("#panel").close());
  $("#panel").addEventListener("click", (e) => {
    if (e.target === $("#panel")) return $("#panel").close();
    const a = e.target.closest("a[data-person], a[data-nursery]");
    if (!a) return;
    e.preventDefault();
    a.dataset.person ? showPerson(a.dataset.person) : showNursery(a.dataset.nursery);
  });
  const openRow = (tr) => state.view === "nurseries" ? showNursery(tr.dataset.id) : showPerson(tr.dataset.id);
  $("#grid tbody").addEventListener("click", (e) => { if (!e.target.closest("[data-stop]")) { const tr = e.target.closest("tr"); tr && openRow(tr); } });
  $("#grid tbody").addEventListener("keydown", (e) => {
    const tr = e.target.closest("tr"); if (!tr || e.target !== tr) return;
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openRow(tr); }
    if (e.key === "ArrowDown") { e.preventDefault(); tr.nextElementSibling?.focus(); }
    if (e.key === "ArrowUp") { e.preventDefault(); tr.previousElementSibling?.focus(); }
  });
  setupEditing();
}

/* ---------- changes page ---------- */

function changeLabel(c) {
  const what = { nursery: "Nursery", nursery_codes: "Nursery code", cooperator: "Cooperator", event: "Calendar date", appointment: "Role", person: "Person", contact: "Contact", t3_folder: "T3 folder" }[c.entity_type] || c.entity_type;
  if (c.field === "*create") return { cooperator: "New cooperator", event: "New calendar date", appointment: "New coordinator or contact", contact: "New email or phone", t3_folder: "New T3 folder" }[c.entity_type] || "New " + what;
  if (c.field === "*verified") return "Confirmed still correct";
  if (c.field === "active") return `${what} removed`;
  return `${what}: ${c.field.replace(/_/g, " ")}`;
}
const actorName = (c) => c.actor.startsWith("system:") ? "Automatic T3 check" : c.actor.startsWith("cli:") ? "Command line" : c.actor_name;
const STATUS = { pending: "Waiting for approval", applied: "Applied", rejected: "Rejected", reverted: "Undone" };
function changeRow(c, admin) {
  const undoable = admin && c.status === "applied" && c.kind !== "undo" && c.kind !== "confirm";
  return `<tr><td>${esc(fmtDate(c.created_at))}</td><td>${esc(actorName(c))} <span class="tag">${esc(c.actor_role)}</span></td>
    <td>${c.nursery_id ? `<a href="./#nursery/${esc(c.nursery_id)}">${esc(c.nursery_name || c.nursery_id)}</a>` : ""}</td>
    <td>${esc(c.kind === "undo" ? "Undo: " + changeLabel(c) : changeLabel(c))}</td><td class="long">${c.kind === "create" ? "" : fmtVal(c.old_value)}</td><td class="long">${fmtVal(c.new_value)}</td>
    <td>${esc(STATUS[c.status])}${c.needs_review ? ' <span class="tag">to look over</span>' : ""}${c.decided_by_name && c.status !== "pending" && c.decided_by !== c.actor ? `<div class="sub">by ${esc(c.decided_by_name)}</div>` : ""}</td>
    <td class="long">${esc([c.note, c.kind !== "undo" && c.source !== c.note ? c.source : "", c.decision_note].filter(Boolean).join(" · "))}</td>
    <td>${undoable ? `<button class="ghost" data-cact="undo" data-id="${esc(c.id)}">Undo</button>` : ""}</td></tr>`;
}
function queueCard(c, actions) {
  return `<li class="card"><strong>${esc(changeLabel(c))}</strong> · <a href="./#nursery/${esc(c.nursery_id)}">${esc(c.nursery_name || "")}</a>
    <div class="line">${c.kind === "create" ? "" : fmtVal(c.old_value) + " → "}${fmtVal(c.new_value)}</div>
    <div class="sub">${esc(actorName(c))} (${esc(c.actor_role)}) · ${esc(fmtDate(c.created_at))}${c.note ? " · " + esc(c.note) : ""}</div>
    <div class="actions"><input class="cnote" data-id="${esc(c.id)}" placeholder="Note (optional)" aria-label="Decision note">${actions.map(([a, l]) => `<button class="${a === "approve" || a === "ack" ? "primary" : "ghost"}" data-cact="${a}" data-id="${esc(c.id)}">${l}</button>`).join("")}</div></li>`;
}
function accessCard(r) {
  return `<li class="card"><strong>${esc(r.name)}</strong> · ${mailto(r.email)}${r.institution ? ` · ${esc(r.institution)}` : ""}
    <div class="line">Asks to join <a href="./#nursery/${esc(r.nursery_id)}">${esc(r.nursery)}</a> as ${esc(TEAM_ROLES[r.team_role] || r.team_role)}</div>
    ${r.message ? `<div class="line">“${esc(r.message)}”</div>` : ""}
    <div class="line">Verification files: ${r.files.length ? r.files.map((f) => `<a href="api/access-requests/${esc(r.id)}/files/${esc(f.id)}" target="_blank" rel="noopener">${esc(f.filename)}</a>`).join(", ") : "none attached"}</div>
    <div class="sub">Email confirmed ${esc(fmtDate(r.verified_at))} · not on record for this nursery</div>
    <div class="actions"><input class="anote" data-id="${esc(r.id)}" placeholder="Note to the requester (optional)" aria-label="Note">
    <button class="primary" data-aact="approve" data-id="${esc(r.id)}">Approve</button><button class="ghost" data-aact="deny" data-id="${esc(r.id)}">Deny</button></div></li>`;
}
function suggestionCard(s) {
  return `<li class="card"><strong>${esc(s.name)}</strong> · ${mailto(s.email)} · <a href="./#nursery/${esc(s.nursery_id)}">${esc(s.nursery)}</a>
    <div class="line">“${esc(s.message)}”</div>
    <div class="sub">${esc(fmtDate(s.created_at))} · make the edit on the nursery's page, then mark it resolved</div>
    <div class="actions"><input class="snote" data-id="${esc(s.id)}" placeholder="Note (optional)" aria-label="Note">
    <button class="primary" data-sact="resolve" data-id="${esc(s.id)}">Resolved</button><button class="ghost" data-sact="dismiss" data-id="${esc(s.id)}">Dismiss</button></div></li>`;
}
async function initChanges() {
  $("#changes").hidden = false; $("#nav-changes").setAttribute("aria-current", "page");
  const admin = ME.user.role === "admin";
  $("#cnote").textContent = admin ? "Every edit is recorded here, by people and by automatic checks. Undo adds a new entry; nothing is deleted."
    : "Changes to your nurseries. Coordinators decide their team's edits to nursery details, calendar and cooperators; admins decide the rest.";
  const load = async () => {
    const qs = new URLSearchParams(Object.entries({ status: $("#cstatus").value, actor_role: $("#cactor").value }).filter(([, v]) => v));
    const [all, pending, review, access, suggested] = await Promise.all([api("api/changes?" + qs), api("api/changes?status=pending"),
      admin ? api("api/changes?needs_review=1") : [], api("api/access-requests"), admin ? api("api/suggestions") : []]);
    $("#suggest-queue").innerHTML = admin ? `<h2 class="h2">Suggested corrections <span class="count">${suggested.length}</span></h2>
      ${suggested.length ? `<ul class="plain">${suggested.map(suggestionCard).join("")}</ul>` : '<p class="sub">Nothing waiting. Visitors send these from a nursery\'s page.</p>'}` : "";
    const decidable = pending.filter((c) => c.can_decide);
    $("#access-queue").innerHTML = access.length || admin ? `<h2 class="h2">Team access requests <span class="count">${access.length}</span></h2>
      ${access.length ? `<ul class="plain">${access.map(accessCard).join("")}</ul>` : '<p class="sub">Nothing waiting. Requests that match an email on record are approved automatically.</p>'}` : "";
    $("#change-queue").innerHTML = `<div class="queues">
      <div><h2 class="h2">Edits waiting for approval <span class="count">${decidable.length}</span></h2>${decidable.length ? `<ul class="plain">${decidable.map((c) => queueCard(c, [["approve", "Approve"], ["reject", "Reject"]])).join("")}</ul>` : '<p class="sub">Nothing waiting.</p>'}</div>
      ${admin ? `<div><h2 class="h2">Applied by nursery teams, to look over <span class="count">${review.length}</span></h2>${review.length ? `<ul class="plain">${review.map((c) => queueCard(c, [["ack", "Looks right"], ["undo", "Undo"]])).join("")}</ul>` : '<p class="sub">Nothing to look over.</p>'}</div>` : ""}</div>`;
    $("#cgrid tbody").innerHTML = all.map((c) => changeRow(c, admin)).join("");
    $("#ccount").textContent = `${all.length} change${all.length === 1 ? "" : "s"}`;
    const n = decidable.length + review.length + access.length + suggested.length;
    $("#attention").textContent = n; $("#attention").hidden = !n;
  };
  $("#cstatus").addEventListener("change", load); $("#cactor").addEventListener("change", load);
  $("#changes").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-cact], button[data-aact], button[data-sact]"); if (!b) return;
    b.disabled = true;
    try {
      if (b.dataset.cact) await post(`api/changes/${b.dataset.id}/${b.dataset.cact}`, { note: $(`.cnote[data-id="${b.dataset.id}"]`)?.value || "" });
      else if (b.dataset.aact) await post(`api/access-requests/${b.dataset.id}/${b.dataset.aact}`, { note: $(`.anote[data-id="${b.dataset.id}"]`)?.value || "" });
      else await post(`api/suggestions/${b.dataset.id}/${b.dataset.sact}`, { note: $(`.snote[data-id="${b.dataset.id}"]`)?.value || "" });
    } catch (err) { alert(err.message); }
    load();
  });
  await load();
}

/* ---------- research review page ---------- */

let REVIEW = [];
function renderReview() {
  const admin = ME.user.role === "admin";
  const cat = $("#rcat").value, t = $("#rq").value.toLowerCase();
  const list = REVIEW.filter((r) => (!cat || r.category === cat) && (!t || JSON.stringify(r).toLowerCase().includes(t)));
  $("#rcount").textContent = `${list.length} of ${REVIEW.length} items`;
  $("#rgrid tbody").innerHTML = list.map((r) => `<tr>
    <td>${esc(r.category)}</td><td class="long"><strong>${esc(r.record_label)}</strong></td><td>${esc(r.field)}</td>
    <td class="long">${esc(r.original_value)}</td>
    <td class="long">${esc(r.researched_value)}${r.supported_claims ? `<details><summary>Evidence</summary><p>${esc(r.supported_claims)}</p><p class="sub">Not established: ${esc(r.not_supported)}</p>${r.disposition_sources.map((s) => `<p class="sub">${link(s.url, s.title) || esc(s.title)}: “${esc(s.excerpt)}”</p>`).join("")}<p class="sub">${esc(r.assessed_by)}</p></details>` : ""}</td>
    <td class="long">${link(r.source_url, r.source_title) || esc(r.source_title)}</td><td>${esc(r.source_date)}</td><td>${esc((r.date_checked || "").slice(0, 10))}</td>
    <td>${esc(r.assessment)}</td><td>${esc(r.role_period)}</td><td class="long">${esc(r.limitation)}</td><td class="long">${esc(r.next_action)}</td>
    <td class="long">${r.decisions.map((d) => `<div><strong>${esc(cap(d.decision))}</strong> · ${esc(d.reviewer)} <span class="sub">${esc(d.created_at.slice(0, 10))}</span>${d.note ? `<br><span class="sub">${esc(d.note)}</span>` : ""}</div>`).join("")}
      ${admin ? `<form class="decide" data-id="${esc(r.id)}"><select name="decision" aria-label="Decision">${r.proposal_id ? '<option value="accept">Accept</option><option value="reject">Reject</option>' : ""}<option value="needs more evidence">Needs more evidence</option><option value="note">Note</option></select>
        <textarea name="note" rows="2" placeholder="Reason or note" aria-label="Note"></textarea><button class="ghost">Record</button></form>` : ""}</td></tr>`).join("");
}
async function initReview() {
  $("#review").hidden = false; $("#nav-review").setAttribute("aria-current", "page");
  REVIEW = await api("api/review");
  const cats = uniq(REVIEW.map((r) => r.category));
  $("#rcat").innerHTML = `<option value="">All</option>` + cats.map((c) => `<option${c === "Pending proposal" ? " selected" : ""}>${esc(c)}</option>`).join("");
  $("#rnote").textContent = ME.user.role === "admin" ? `Decisions are saved with your name (${ME.user.name || ME.user.email}) and the time.`
    : "Read-only: admins record decisions. Automated assessments check whether a source supports a claim; they are not approvals.";
  $("#rcat").addEventListener("change", renderReview); $("#rq").addEventListener("input", renderReview);
  $("#rgrid tbody").addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await post(`api/review/${e.target.dataset.id}/decision`, Object.fromEntries(new FormData(e.target))); }
    catch (err) { alert(err.message); return; }
    REVIEW = await api("api/review"); renderReview();
  });
  renderReview();
}

/* ---------- accounts page ---------- */

const accountLabel = (u) => u.superadmin ? "Super admin" : { admin: "Admin", member: "Nursery team", viewer: "Viewer" }[u.role];
async function initAdmin() {
  $("#admin").hidden = false; $("#nav-admin").setAttribute("aria-current", "page");
  const superadmin = ME.user.superadmin;
  $("#anote").textContent = "Accounts sign in with a one-time emailed link; there are no passwords. Nursery team accounts can edit only their own nurseries. "
    + (superadmin ? "Super admins are set by SUPERADMIN_EMAILS on the server and can't be changed here." : "Only a super admin can add or change admin accounts.");
  const form = $("#add-user");
  const field = (name) => form.elements.namedItem(name);
  field("role").innerHTML = [["member", "Nursery team"], ["viewer", "Viewer"], ...(superadmin ? [["admin", "Admin"]] : [])].map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
  field("team_role").innerHTML = Object.entries(TEAM_ROLES).map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
  const nurseries = await api("api/nurseries");
  field("nursery").innerHTML += [...nurseries].sort((a, b) => a.name.localeCompare(b.name)).map((n) => `<option value="${esc(n.id)}">${esc(n.name)}</option>`).join("");
  const flash = (m) => { $("#aflash").textContent = m; $("#aflash").hidden = !m; };
  const load = async () => {
    const users = await api("api/users");
    $("#ugrid tbody").innerHTML = users.map((u) => {
      const locked = u.superadmin || (u.role === "admin" && !superadmin);
      const role = locked ? esc(accountLabel(u)) : `<select data-role="${esc(u.id)}" aria-label="Account type for ${esc(u.email)}">${[["member", "Nursery team"], ["viewer", "Viewer"], ...(superadmin ? [["admin", "Admin"]] : [])].map(([v, l]) => `<option value="${v}"${u.role === v ? " selected" : ""}>${l}</option>`).join("")}</select>`;
      const name = `<input class="cell" data-name="${esc(u.id)}" value="${esc(u.name)}" aria-label="Name for ${esc(u.email)}"${u.role === "admin" && !superadmin && u.id !== ME.user.id ? " disabled" : ""}>`;
      return `<tr><td>${esc(u.email)}</td><td>${name}</td><td>${role}</td>
        <td>${u.memberships.map((m) => `<span class="who">${esc(m.nursery)} <span class="tag">${esc(TEAM_ROLES[m.team_role])}</span></span>`).join("")}</td>
        <td>${esc(fmtDate(u.last_login_at))}</td>
        <td>${locked ? (u.active ? "Active" : "Inactive") : `<button class="ghost" data-active="${u.active ? 0 : 1}" data-id="${esc(u.id)}">${u.active ? "Deactivate" : "Reactivate"}</button>`}</td></tr>`;
    }).join("");
  };
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const v = Object.fromEntries(new FormData(form));
    try {
      await post("api/users", { email: v.email, name: v.name, role: v.role, memberships: v.nursery ? { [v.nursery]: v.team_role } : null });
      flash(`Saved ${v.email}. They can sign in from the sign-in page with that address.`); form.reset(); load();
    } catch (err) { flash(err.message); }
  });
  $("#ugrid").addEventListener("change", async (e) => {
    const s = e.target.closest("select[data-role], input[data-name]"); if (!s) return;
    const [id, body] = s.dataset.role ? [s.dataset.role, { role: s.value }] : [s.dataset.name, { name: s.value.trim() }];
    try { await post(`api/users/${id}`, body); flash("Account updated."); } catch (err) { flash(err.message); }
    load();
  });
  $("#ugrid").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-active]"); if (!b) return;
    try { await post(`api/users/${b.dataset.id}`, { active: b.dataset.active === "1" }); flash("Account updated."); } catch (err) { flash(err.message); }
    load();
  });
  await load();
}

/* ---------- start ---------- */

function renderAccount() {
  const u = ME.user;
  if (STATIC) return;
  if (!u) {
    $("#account").innerHTML = '<a class="btn ghost" href="request-access">Request team access</a> <a class="btn primary" href="login">Sign in</a>';
    return;
  }
  const teams = Object.entries(u.memberships || {});
  const label = u.superadmin ? "Super admin" : u.role === "admin" ? "Admin" : teams.length ? teams.map(([, r]) => TEAM_ROLES[r]).filter((v, i, a) => a.indexOf(v) === i).join(", ") : cap(u.role);
  $("#account").innerHTML = `<span class="me">${esc(u.name || u.email)} <span class="tag">${esc(label)}</span></span> <button class="ghost" id="signout">Sign out</button>`;
  $("#signout").addEventListener("click", async () => { await post("auth/logout"); location.href = "./"; });
  const canEdit = u.role === "admin" || teams.length > 0;
  $("#nav").hidden = false;  // signed-in people move between the directory and their pages; visitors only browse
  $("#nav-changes").hidden = !canEdit;
  $("#nav-review").hidden = false;
  $("#nav-admin").hidden = u.role !== "admin";
  if (canEdit) {
    $("#editmode").hidden = false;
    const on = localStorage.getItem("editing") !== "0";
    $("#editing").checked = on; document.body.classList.toggle("editing", on);
    $("#editing").addEventListener("change", (e) => {
      localStorage.setItem("editing", e.target.checked ? "1" : "0");
      document.body.classList.toggle("editing", e.target.checked);
      if (CURRENT) refresh("");
    });
  }
}

function setupSuggestions() {
  $("#panel").addEventListener("submit", async (e) => {
    const form = e.target.closest("form.suggest-form"); if (!form) return;
    e.preventDefault();
    const button = form.querySelector("button[type=submit]"); button.disabled = true;
    try {
      const r = await post("api/suggestions", { nursery_id: form.dataset.nursery, ...Object.fromEntries(new FormData(form)) });
      form.replaceWith(Object.assign(document.createElement("p"), { className: "flash", textContent: r.message }));
    } catch (err) {
      button.disabled = false;
      let msg = form.querySelector(".error");
      if (!msg) { msg = Object.assign(document.createElement("p"), { className: "error" }); form.prepend(msg); }
      msg.textContent = err.message;
    }
  });
}

async function initDirectory() {
  $("#directory").hidden = false; $("#nav-directory").setAttribute("aria-current", "page");
  const [summary, nurseries, people, site] = await Promise.all([api("api/summary"), api("api/nurseries"), api("api/people"), STATIC ? api("api/site") : null]);
  DATA = { nurseries, people };
  setupSuggestions();
  CORRECTIONS = summary.corrections_email || "";
  renderStats(summary, site);
  if (summary.attention) { $("#attention").textContent = summary.attention; $("#attention").hidden = false; }
  document.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));
  $(".seg").addEventListener("keydown", (e) => { if (e.key === "ArrowRight" || e.key === "ArrowLeft") { const v = state.view === "nurseries" ? "people" : "nurseries"; setView(v); $(`#tab-${v}`).focus(); } });
  $("#q").addEventListener("input", (e) => { state.q = e.target.value; render(); });
  $("#reset").addEventListener("click", () => { state.q = ""; $("#q").value = ""; state.extra.clear(); setView(state.view); });
  $("#cols").addEventListener("click", () => { const m = $("#colmenu"); m.hidden = !m.hidden; $("#cols").setAttribute("aria-expanded", String(!m.hidden)); });
  const h = location.hash;
  setView(h.startsWith("#people") || h.startsWith("#person/") ? "people" : "nurseries");
  openFromHash(h);
  window.addEventListener("hashchange", () => openFromHash(location.hash));
}
function openFromHash(h) {
  if (h.startsWith("#nursery/")) showNursery(decodeURIComponent(h.slice(9)));
  if (h.startsWith("#person/")) showPerson(decodeURIComponent(h.slice(8)));
}

(async function start() {
  ME = await api("api/me");
  renderAccount();
  setupPanel();
  const page = location.pathname.split("/").pop();
  if (!STATIC && ME.user && page === "changes" && !$("#nav-changes").hidden) return initChanges();
  if (!STATIC && ME.user && page === "review") return initReview();
  if (!STATIC && ME.user && page === "admin" && ME.user.role === "admin") return initAdmin();
  return initDirectory();
})().catch((e) => {
  document.querySelector("main:not([hidden])")?.insertAdjacentHTML("afterbegin", `<p class="note error">Couldn't load the dashboard: ${esc(e.message)}</p>`)
    ?? document.body.insertAdjacentHTML("beforeend", `<p class="note error">Couldn't load the dashboard: ${esc(e.message)}</p>`);
});
