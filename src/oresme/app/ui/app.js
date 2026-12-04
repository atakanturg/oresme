"use strict";

const TOKEN = document.querySelector('meta[name=oresme-token]').content;
const $ = (selector) => document.querySelector(selector);
const main = $("#main");
const enc = encodeURIComponent;
const projectUrl = (name, page = "overview") => "#/p/" + enc(name) + (page === "overview" ? "" : "/" + page);
const fileUrl = (name, rel) => `/files/${enc(name)}/${rel.split("/").map(enc).join("/")}`;
const providerName = (name) => ({ "claude-code": "Claude Code", codex: "Codex", ollama: "Ollama" })[name] || name;
const disciplineName = (name) => ({ mechanical: "Mechanical", electronics: "Electronics" })[name] || name;
const draft = { request: "", discipline: "" };
let workspace, routeVersion = 0, lastJob = "";

function h(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child != null && child !== false) node.append(child.nodeType ? child : String(child));
  }
  return node;
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Oresme-Token": TOKEN },
    body: JSON.stringify(body)
  };
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

const box = (message) => h("p", { class: "err", role: "alert" }, message);
const caption = (message) => h("p", { class: "muted measure" }, message);
const button = (label, onclick, primary = false) => h("button", { type: "button", class: primary ? "btn primary" : "btn", onclick }, label);
const link = (label, href, primary = false) => h("a", { class: primary ? "btn primary" : "btn", href }, label);
const pageHead = (title, subtitle) => h("header", { class: "page-head" }, h("h1", {}, title), subtitle && caption(subtitle));
function show(...nodes) {
  main.replaceChildren(...nodes);
  main.focus({ preventScroll: true });
  window.scrollTo(0, 0);
}
const field = (label, input, help = null) => h("div", { class: "field" }, h("label", { for: input.id }, label), input, help);
const badge = (label, type) => h("span", { class: "badge " + type }, label);
const statusBadge = (passed) => passed === true ? badge("Verified", "verified")
  : passed === false ? badge("Verification incomplete", "notverified") : badge("Awaiting checks", "");
const details = (title, content) => h("details", { class: "details" }, h("summary", {}, title), content);
const markdown = (text) => h("pre", { class: "md" }, text);

function promptTitle(request, fallback) {
  const title = (request || "").trim().split("\n")[0].trim();
  if (!title) return fallback;
  const shortened = title.length > 82 ? title.slice(0, 80).replace(/\s+\S*$/, "") + "…" : title;
  return shortened.charAt(0).toUpperCase() + shortened.slice(1);
}

async function loadWorkspace(refresh = false) {
  if (refresh || !workspace) workspace = await api("/api/state");
  const provider = workspace.providers.find(p => p.name === workspace.config.provider);
  $("#provider-status").textContent = workspace.configured
    ? providerName(workspace.config.provider) + (provider?.usable ? " connected" : " needs attention")
    : "Connect an AI tool";
  return workspace;
}

function jobLink() {
  return lastJob ? h("a", { href: "#/jobs/" + lastJob, class: "textlink" }, "Last job") : null;
}

async function home(version) {
  const config = workspace ? loadWorkspace() : loadWorkspace(true);
  const [ws, projects] = await Promise.all([config, api("/api/projects")]);
  if (version !== routeVersion) return;
  const head = pageHead("Projects", projects.length ? null : "Design parts and circuits, review the checks, and export the files.");
  if (!projects.length) {
    const ready = ws.configured;
    show(head, h("section", { class: "panel empty narrow" },
      h("h2", {}, ready ? "Start your first design" : "Connect your AI tool"),
      caption(ready ? "Begin with a part or circuit you can describe in a few sentences." : "Link a tool you already use, then describe your first part or circuit."),
      h("div", { class: "row" }, ready ? link("Start a design", "#/new", true) : link("Set up Oresme", "#/settings", true), jobLink())));
    return;
  }
  const rows = [...projects].sort((a, b) => b.when.localeCompare(a.when) || a.name.localeCompare(b.name)).map(p => {
    return h("li", {}, h("a", { class: "project-row", href: projectUrl(p.name) },
      h("span", {}, h("span", { class: "project-name" }, promptTitle(p.request, p.name)),
        h("span", { class: "muted small" }, disciplineName(p.discipline), p.when ? " · " + p.when.slice(0, 10) : "")),
      h("span", { class: "row" }, statusBadge(p.delivered), h("span", { class: "project-arrow", "aria-hidden": "true" }, "↗"))));
  });
  const list = h("ul", { class: "project-list" }, rows);
  const empty = h("p", { class: "muted", role: "status", hidden: true }, "No matching projects.");
  const search = projects.length > 1 ? h("input", { type: "search", placeholder: "Search projects", "aria-label": "Search projects",
    oninput: event => {
      const query = event.target.value.trim().toLowerCase();
      rows.forEach(row => { row.hidden = !row.textContent.toLowerCase().includes(query); });
      empty.hidden = rows.some(row => !row.hidden);
      list.hidden = !empty.hidden;
    }
  }) : null;
  show(head, h("div", { class: "stack" }, search || lastJob ? h("div", { class: "row split" }, search && h("div", { class: "field short" }, search), jobLink()) : null, list, empty));
}

async function settings(version, refresh = false) {
  const ws = await loadWorkspace(refresh);
  if (version !== routeVersion) return;
  const selected = ws.providers.find(p => p.name === ws.config.provider && p.usable);
  const recommended = selected || ws.providers.find(p => p.auth === "ok" && p.usable);
  const options = ws.providers.map(p => h("label", { class: "provider-option" },
    h("input", { type: "radio", name: "provider", value: p.name, disabled: !p.usable, checked: recommended === p }),
    h("span", { class: "provider-copy" }, h("strong", {}, providerName(p.name)),
      p.note || p.models.length ? h("span", { class: "muted small" }, p.note || p.models.slice(0, 3).join(", ")) : null),
    badge(p.usable ? (p.auth === "ok" ? "Ready" : "Check sign-in") : (p.found ? "Setup needed" : "Unavailable"), p.auth === "ok" ? "verified" : "")));
  const model = h("input", { id: "model", value: ws.config.model, placeholder: "Provider default" });
  const folder = h("input", { id: "folder", value: ws.config.projects_dir, required: true });
  const output = h("div", { role: "status" });
  const save = h("button", { type: "submit", class: "btn primary", disabled: !ws.providers.some(p => p.usable) }, ws.configured ? "Save settings" : "Continue");
  const redetect = button("Check again", async () => {
    redetect.disabled = true;
    try { await settings(version, true); }
    catch (error) { output.replaceChildren(box(error.message)); }
    finally { redetect.disabled = false; }
  });
  const form = h("form", { class: "panel narrow", onsubmit: async event => {
    event.preventDefault();
    const provider = new FormData(form).get("provider");
    if (!provider) return output.replaceChildren(box("Choose an available AI tool."));
    save.disabled = true;
    output.replaceChildren();
    try {
      await api("/api/config", { provider, model: model.value.trim(), projects_dir: folder.value.trim() });
      workspace = null;
      if (version !== routeVersion) return;
      if (ws.configured) {
        await loadWorkspace();
        output.textContent = "Settings saved.";
      } else location.hash = "#/new";
    } catch (error) { output.replaceChildren(box(error.message)); }
    finally { save.disabled = false; }
  } },
  h("fieldset", {}, h("legend", {}, "AI provider"), options),
  field("Model (optional)", model), field("Projects folder", folder),
  h("div", { class: "row form-actions" }, save, redetect), output);
  show(pageHead(ws.configured ? "Settings" : "Connect your AI",
    "Choose an AI tool already installed on this computer. Sign-in stays in that tool."), form);
}

const EXAMPLES = [
  ["Shelf bracket", "mechanical", "A 60 mm L-bracket, 3 mm thick, with two M4 holes, printed in PLA."],
  ["Phone stand", "mechanical", "A stand that holds a phone at 60 degrees and prints without supports."],
  ["LED indicator", "electronics", "A 5 V LED indicator with a series resistor for about 15 mA."]
];

function startJob(job) {
  lastJob = job.id;
  location.hash = "#/jobs/" + job.id;
}

async function newProject(version) {
  const ws = await loadWorkspace();
  if (version !== routeVersion) return;
  if (!ws.configured) return settings(version);
  if (!ws.providers.some(p => p.name === ws.config.provider && p.usable)) {
    show(pageHead("New project"), h("div", { class: "panel narrow" }, h("h2", {}, "Connect an available AI tool"),
      h("div", { class: "row" }, link("Open settings", "#/settings", true))));
    return;
  }
  const request = h("textarea", { id: "req", required: true, placeholder: "Include key dimensions, material, and what the design needs to do.",
    oninput: event => { draft.request = event.target.value; } }, draft.request);
  const discipline = h("select", { id: "discipline", onchange: event => { draft.discipline = event.target.value; } },
    h("option", { value: "" }, "Auto-detect"),
    ...ws.disciplines.map(name => h("option", { value: name, selected: name === draft.discipline }, disciplineName(name))));
  const output = h("div", { role: "status" });
  const submit = h("button", { type: "submit", class: "btn primary" }, "Continue");
  const direct = h("button", { type: "submit", class: "btn" }, "Build as written");
  const build = async (text, type, coachAnswers) => {
    const job = await api("/api/projects", { request: text, discipline: type || null, coach_answers: coachAnswers });
    Object.assign(draft, { request: "", discipline: "" });
    startJob(job);
  };
  const form = h("form", { class: "panel", onsubmit: async event => {
    event.preventDefault();
    const text = request.value.trim();
    if (!text) return output.replaceChildren(box("Describe what you want to make."));
    const skip = event.submitter === direct;
    submit.disabled = direct.disabled = true;
    output.textContent = skip ? "Starting build…" : "Reviewing your request…";
    try {
      if (skip) {
        await build(text, discipline.value);
        return;
      }
      const response = await api("/api/coach", { request: text });
      if (version !== routeVersion) return;
      if (response.questions.length) show(pageHead("Review your brief", "Answer what you know. Blank fields use the suggested defaults."),
        coachForm(text, response.questions, answers => build(text, discipline.value, answers), () => newProject(version)));
      else await build(text, discipline.value);
    } catch (error) { output.replaceChildren(box(error.message)); }
    finally { submit.disabled = direct.disabled = false; }
  } }, field("Design brief", request),
  h("div", { class: "stack compact" }, h("p", { class: "muted small" }, "Try an example"),
    h("div", { class: "row" }, EXAMPLES.map(([name, type, example]) => h("button", {
      type: "button", class: "chip", onclick: () => {
        request.value = draft.request = example;
        discipline.value = draft.discipline = type;
        request.focus();
      }
    }, name)))),
  field("Design type", discipline), h("div", { class: "row form-actions" }, submit, direct), output);
  show(pageHead("New project", "Describe a part or circuit in plain language."), h("div", { class: "narrow" }, form));
}

function coachForm(request, questions, build, back) {
  const inputs = questions.map((q, index) => h("input", { id: "answer-" + index, placeholder: q.default }));
  const output = h("div", { role: "status" });
  const submit = h("button", { type: "submit", class: "btn primary" }, "Start build");
  return h("form", { class: "panel narrow", onsubmit: async event => {
    event.preventDefault();
    const answers = Object.fromEntries(questions.map((q, i) => [q.topic, inputs[i].value.trim()]).filter(([, answer]) => answer));
    submit.disabled = true;
    output.textContent = "Starting build…";
    try { await build(answers); }
    catch (error) { output.replaceChildren(box(error.message)); submit.disabled = false; }
  } }, h("p", { class: "callout measure" }, request),
  ...questions.map((q, i) => h("div", { class: "question" },
    field(q.question, inputs[i], h("p", { class: "small muted" }, "Default: " + q.default)),
    details("Why this matters", h("p", { class: "question-explanation muted small" }, [q.why, q.tradeoff].filter(Boolean).join(" "))))),
  h("div", { class: "row form-actions" }, submit, button("Back to brief", back)), output);
}

function createJobStatus(kind, job) {
  const result = job.result || {};
  if (job.status === "error") return ["Job interrupted", job.error];
  if (kind === "export") {
    const failures = Object.values(result.files || {}).filter(value => value === "FAILED").length;
    return [failures ? "Export completed with errors" : "Exports ready",
      failures ? `${failures} format${failures === 1 ? "" : "s"} could not be exported. See the export report for details.` : ""];
  }
  if (kind === "print") return result.printable ? ["Print analysis complete", ""]
    : ["Print analysis unavailable", result.text];
  return [kind === "edit" ? "Revision ready" : "Design ready",
    result.delivered ? "The design passed its listed checks." : "Open the project to review the checks that still need attention."];
}

async function jobPage(id, version) {
  let job = await api("/api/jobs/" + id);
  if (version !== routeVersion) return;
  lastJob = id;
  const labels = { create: "Building your design", edit: "Building the revision", export: "Generating exports", print: "Analysing for printing" };
  const log = h("pre", { class: "log", tabindex: "0" }, job.events.join("\n"));
  const stateLine = h("p", { class: "job-state muted", role: "status" }, "In progress. You can return from Projects.");
  const heading = h("h1", {}, labels[job.kind] || "Running job");
  const output = h("div", { class: "stack narrow" });
  const logPanel = details("Activity log", log);
  show(h("div", { class: "page-head" }, heading, stateLine), h("div", { class: "stack narrow" }, output, logPanel));
  while (job.status === "running") {
    await new Promise(resolve => setTimeout(resolve, 950));
    if (version !== routeVersion) return;
    try { job = await api(`/api/jobs/${id}?since=${job.next}`); }
    catch (error) {
      if (version === routeVersion) output.replaceChildren(box(error.message), h("div", {}, button("Reconnect", route)));
      return;
    }
    if (version !== routeVersion) return;
    if (job.events.length) log.append(document.createTextNode((log.textContent ? "\n" : "") + job.events.join("\n")));
  }
  const [title, message] = createJobStatus(job.kind, job);
  heading.textContent = title;
  stateLine.classList.remove("job-state");
  stateLine.textContent = message || "";
  const result = job.result || {};
  const project = result.project || job.project;
  const section = ({ export: "exports", print: "print" })[job.kind] || "overview";
  output.replaceChildren(h("div", { class: "row" }, project ? link(section === "overview" ? "Open project" : section === "exports" ? "View files" : "Back to print", projectUrl(project, section), true)
    : link(job.kind === "create" && job.status === "error" ? "Back to brief" : "Projects", job.kind === "create" ? "#/new" : "#/", true)),
  result.summary ? details("Run summary", markdown(result.summary)) : h("div", { hidden: true }));
  if (job.kind === "print" && result.printable) output.append(printSummary(result));
}

const SECTION_LABELS = { overview: "Overview", model: "Preview", requirements: "Checks", exports: "Files", print: "Print", history: "History" };

async function projectPage(name, section, version) {
  const p = await api("/api/projects/" + enc(name));
  if (version !== routeVersion) return;
  const sections = Object.keys(SECTION_LABELS).filter(page => page !== "print" || p.discipline === "mechanical");
  if (!sections.includes(section)) section = "overview";
  const nav = h("nav", { class: "sections", "aria-label": "Project sections" }, sections.map(page =>
    h("a", { href: projectUrl(name, page), "aria-current": page === section ? "page" : null }, SECTION_LABELS[page])));
  const head = h("header", { class: "page-head" }, h("p", {}, h("a", { href: "#/", class: "textlink small" }, "← Projects")),
    h("h1", { class: "project-title" }, promptTitle(p.request, name)),
    h("div", { class: "row" }, h("span", { class: "muted small" }, disciplineName(p.discipline)), statusBadge(p.delivered)));
  const contents = {
    overview: projectOverview, model: modelView, requirements: requirementsView, exports: exportsView, print: printView, history: historyView
  };
  show(head, nav, contents[section](p));
  nav.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest", inline: "nearest" });
}

function action(label, path, body, primary = true) {
  const output = h("div", { role: "status" });
  const trigger = button(label, async () => {
    trigger.disabled = true;
    output.replaceChildren();
    try { startJob(await api(path, body())); }
    catch (error) { output.replaceChildren(box(error.message)); trigger.disabled = false; }
  }, primary);
  return h("div", { class: "stack compact" }, h("div", {}, trigger), output);
}

function projectOverview(p) {
  const report = p.report;
  const checks = report.requirements.filter(r => ["PASS", "FAIL", "UNMEASURED"].includes(r.status));
  const counts = { Passed: checks.filter(r => r.status === "PASS").length, Failed: checks.filter(r => r.status === "FAIL").length,
    Unmeasured: checks.filter(r => r.status === "UNMEASURED").length };
  const revision = h("textarea", { id: "revision", placeholder: "For example, make the wall 3 mm thick." });
  const apply = action("Apply change", `/api/projects/${enc(p.name)}/edit`, () => ({ change: revision.value }), false);
  const fullBrief = p.request?.trim();
  const briefHasMore = fullBrief && fullBrief.toLowerCase() !== promptTitle(fullBrief, p.name).toLowerCase();
  const handEdits = p.user_changes.length
    ? h("p", { class: "callout muted small" }, "Hand edits detected in " + p.user_changes.join(", ") + ". Previous files are kept in History.") : null;
  return h("div", { class: "workspace-grid" }, h("div", { class: "stack" },
    h("section", { class: "panel" }, h("h2", {}, "Checks at a glance"),
      checks.length ? metrics(counts) : caption("No checks are listed in this project’s report."),
      report.not_verified.length ? h("p", { class: "callout muted small" }, report.not_verified[0]) : null,
      h("div", { class: "row" }, link("Review checks", projectUrl(p.name, "requirements"), true),
        link("View files", projectUrl(p.name, "exports")))),
    briefHasMore ? h("section", { class: "panel" }, h("h2", {}, "Design brief"), h("p", { class: "measure" }, fullBrief)) : null, handEdits),
    h("section", { class: "panel subtle" }, h("h2", {}, "Revise the design"), field("Describe the change", revision), apply));
}

function metrics(values) {
  return h("dl", { class: "metrics" }, Object.entries(values).map(([label, value]) => h("div", {}, h("dt", {}, label), h("dd", {}, value))));
}

function dataTable(headings, rows, className = "") {
  return h("div", { class: "table-wrap", tabindex: "0", role: "region", "aria-label": headings[0] === "Requirement" ? "Requirements table" : "Run history table" },
    h("table", { class: className, role: "table" }, h("thead", { role: "rowgroup" },
      h("tr", { role: "row" }, headings.map(title => h("th", { scope: "col", role: "columnheader" }, title)))),
      h("tbody", { role: "rowgroup" }, rows)));
}

function requirementsView(p) {
  const report = p.report;
  const labels = { PASS: "Passed", FAIL: "Failed", UNMEASURED: "Unmeasured", MANUAL: "Manual", ADVICE: "Advice" };
  const cell = (label, ...content) => h("td", { role: "cell" },
    label && h("span", { class: "mobile-label", "aria-hidden": "true" }, label), ...content);
  const table = dataTable(["Requirement", "Status", "Target", "Measured", "Evidence"], report.requirements.map(r => h("tr", { role: "row" },
    cell(null, h("span", { class: "req-id" }, r.id), r.text), cell(null, badge(labels[r.status] || r.status, r.status)),
    cell("Target", r.target || "—"), cell("Measured", r.value || "—"),
    cell("Evidence", r.evidence ? r.evidence.replace(/_/g, " ") : "—", r.via ? h("div", { class: "muted small" }, r.via) : null))), "requirements");
  const limits = h("section", { class: "panel subtle" }, h("h2", {}, "Limits and next checks"),
    report.not_verified.length ? h("ul", { class: "limits" }, report.not_verified.map(item => h("li", {}, item))) : caption("No additional limits are listed in this report."));
  return h("div", { class: "stack" }, report.requirements.length ? table : h("div", { class: "panel" }, caption("No requirements are listed in this project’s report.")),
    limits, report.brief_details?.length ? h("section", { class: "panel" }, h("h2", {}, "Brief answers and assumptions"),
      h("ul", { class: "limits" }, report.brief_details.map(item => h("li", {}, item)))) : null,
    report.advisories.length ? details("Advisories", h("ul", { class: "limits md" }, report.advisories.map(item => h("li", {}, item)))) : null,
    p.report_md ? details("Full report (REPORT.md)", markdown(p.report_md)) : null);
}

function exportAction(p, label) {
  return action(label, `/api/projects/${enc(p.name)}/export`, () => ({}));
}

function modelView(p) {
  if (!p.has_glb && !p.previews.length && !p.svgs.length) return h("section", { class: "panel empty narrow" },
    h("h2", {}, "No preview yet"), caption("Generate files to see the available model or circuit previews here."), exportAction(p, "Generate files"));
  return h("div", { class: "stack" },
    p.has_glb ? h("model-viewer", { src: fileUrl(p.name, "export/model.glb"), "camera-controls": true, alt: "Interactive model of " + p.name }) : null,
    h("div", { class: "preview-grid" }, [...p.previews, ...p.svgs].map(file => h("figure", {},
      h("img", { class: "view", src: fileUrl(p.name, "export/" + file), loading: "lazy", alt: file.split("/").pop() }),
      h("figcaption", {}, file)))));
}

function exportsView(p) {
  const openMessage = h("p", { class: "muted small", role: "status" });
  const editor = p.discipline === "mechanical" ? "FreeCAD" : "KiCad";
  const open = button("Open in " + editor, async () => {
    open.disabled = true;
    try {
      const result = await api(`/api/projects/${enc(p.name)}/open`, {});
      openMessage.textContent = result.opened ? "Opened in " + editor + "." : result.message;
    } catch (error) { openMessage.replaceChildren(box(error.message)); }
    finally { open.disabled = false; }
  });
  const filenames = p.exports.filter(file => file !== "EXPORTS.md");
  return h("div", { class: "stack" }, h("section", { class: "panel" }, h("h2", {}, "Export files"),
    caption(p.discipline === "mechanical" ? "Use STEP for CAD, STL or 3MF for slicers, and GLB for 3D previews." : "Use native files in KiCad, netlists for circuit tools, and Gerbers for board fabrication."),
    h("div", { class: "row" }, exportAction(p, p.exports.length ? "Regenerate files" : "Generate files"), open), openMessage),
  filenames.length ? h("ul", { class: "file-list" }, filenames.map(file => h("li", {}, h("a", {
    class: "file-row", href: fileUrl(p.name, "export/" + file), download: file.split("/").pop()
  }, h("span", { class: "mono small" }, file), h("span", { class: "muted small", "aria-hidden": "true" }, "Download ↓"))))) : caption("No files exported for this revision."),
  p.exports.includes("EXPORTS.md") ? h("a", { href: fileUrl(p.name, "export/EXPORTS.md"), class: "textlink" }, "Read the export report") : null);
}

function printSummary(r) {
  return h("section", { class: "panel" }, h("h2", {}, r.orientation), metrics({
    "Support area": r.support_pct + "%", "Bed contact": r.bed_mm2 + " mm²", "Longest bridge": r.bridge_mm + " mm"
  }), caption(r.slice ? `Slicer estimate: ${Math.round(r.slice.time_min)} min · ${r.slice.filament_g.toFixed(1)} g · ${r.slice.layers} layers` : r.slicer),
  r.warnings?.length ? h("ul", { class: "limits" }, r.warnings.map(warning => h("li", {}, warning))) : null);
}

function printView(p) {
  const layer = h("input", { id: "layer", type: "number", min: "0.04", max: "1", step: "0.01", value: "0.2", required: true });
  const infill = h("input", { id: "infill", type: "number", min: "0", max: "100", step: "1", value: "15", required: true });
  const output = h("div", { role: "status" });
  const submit = h("button", { type: "submit", class: "btn primary" }, "Analyse for printing");
  return h("div", { class: "stack narrow" }, h("form", { class: "panel", onsubmit: async event => {
    event.preventDefault();
    submit.disabled = true;
    try { startJob(await api(`/api/projects/${enc(p.name)}/print`, { layer_height: +layer.value, infill: +infill.value / 100 })); }
    catch (error) { output.replaceChildren(box(error.message)); submit.disabled = false; }
  } }, h("h2", {}, "Print settings"), caption("Check orientation, supports, and bed contact. PrusaSlicer adds time and filament estimates when available."),
  h("div", { class: "row" }, field("Layer height (mm)", layer), field("Infill (%)", infill)), h("div", {}, submit), output),
  p.print_md ? details("Print report (PRINT.md)", markdown(p.print_md)) : null);
}

function historyView(p) {
  return h("div", { class: "stack" }, h("h2", {}, "Runs"),
    p.runs.length ? dataTable(["Date", "Action", "Result"], [...p.runs].reverse().map(run => h("tr", {},
      h("td", {}, run.t.replace("T", " ")), h("td", {}, run.kind === "new" ? "Created" : run.kind === "edit" ? "Revised" : run.kind),
      h("td", {}, statusBadge(run.delivered))))) : caption("No runs recorded yet."),
    h("section", { class: "panel" }, h("h2", {}, "Archived versions"),
      p.history.length ? h("ul", { class: "limits mono small" }, [...p.history].reverse().map(archive => h("li", {}, "history/" + archive)))
        : caption("Previous versions will appear here after you revise the design."),
      p.changes.length ? h("div", {}, h("h3", {}, "Requested changes"), h("ol", {}, p.changes.map(change => h("li", {}, change)))) : null));
}

async function route() {
  const hash = location.hash || "#/";
  if (hash === "#main") return;
  const version = ++routeVersion;
  const project = hash.match(/^#\/p\/([^/]+)(?:\/([a-z]+))?$/);
  const job = hash.match(/^#\/jobs\/([0-9a-f]+)$/);
  for (const [nav, active] of [[$("#projects-nav"), hash === "#/" || project || job], [$("#settings-nav"), hash === "#/settings"]]) {
    if (active) nav.setAttribute("aria-current", "page");
    else nav.removeAttribute("aria-current");
  }
  try {
    if (project) await projectPage(decodeURIComponent(project[1]), project[2] || "overview", version);
    else if (job) await jobPage(job[1], version);
    else if (hash === "#/new") await newProject(version);
    else if (hash === "#/settings") await settings(version);
    else await home(version);
  } catch (error) {
    if (version === routeVersion) show(pageHead("Unable to open this page"), box(error.message), h("p", {}, link("Projects", "#/")));
  }
}

$(".skip").addEventListener("click", event => {
  event.preventDefault();
  main.focus();
});
window.addEventListener("hashchange", route);
route();
