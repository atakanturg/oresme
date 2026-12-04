# Oresme local app

Run `oresme ui` to open the workspace in a browser. The server listens on this computer; each project keeps its editable files in a local folder.

## Start a project

1. Open Settings and choose an available Claude Code, Codex, or Ollama installation. Use **Check again** after installing a tool or signing in.
2. Select **New project** and describe the part or circuit. An example fills in the brief and selects a design type.
3. Use **Continue** to review suggested questions, or **Build as written** to use the brief directly. In the guided flow, blank answers use the shown defaults. The project keeps your original request, and its report records the answers and assumptions.
4. Open the project when the build finishes. The activity log is available during and after the job. Return to the most recent job from Projects.

## Review a design

| Section | What you can do |
| --- | --- |
| Overview | See check counts, read the brief, and request a revision. |
| Preview | Inspect a 3D model, schematic, or rendered views when available. |
| Checks | Compare measured values to targets, see the evidence source, and read the report and its limits. |
| Files | Generate and download interchange files, or open the editable design in FreeCAD or KiCad on macOS. |
| Print | For mechanical designs, review orientation, supports, bed contact, and optional slicer estimates. |
| History | Read previous runs and see where superseded files are archived. |

Project sections have their own browser links. The job page also has a link while the local server is running. Saved reports and project history live in the project directory.

## Error and empty states
- No projects: set up an AI tool or start the first design from the Projects page.
- No AI ready: Settings screen with the exact fix per tool (`codex login`, `ollama serve`). Build button never silently fails.
- Job failure: red-edged block with the harness/agent message; the project is left untouched (project.edit guarantees this).
- Missing previews: "No previews yet" + one-click export. Missing editor: message instead of a dead button.
- Another job running on a project: 409 "something is already running".
- Stale token (server restarted): "missing or wrong token; reload the page".

## Accessibility and theme

Project sections use links with a current-page indicator. The workspace has a skip link, visible keyboard focus, and text labels for each check status. Job status updates are announced, and the activity log can be opened separately.

On narrow screens, each check displays its target, measured value, and evidence below the requirement. The palette follows the system light or dark mode.

The palette is defined in `src/oresme/app/ui/app.css`.
| Token | Light | Dark |
|---|---|---|
| Background / surface | #f6f4ef / #fffefa | #141b19 / #1b2521 |
| Text / secondary text | #192420 / #5b655f | #f4f0e6 / #b4beb6 |
| Accent | #741b36 | #f0acc2 |

## Technical architecture
- `oresme ui` -> `app.server.serve()`: stdlib WSGI (wsgiref, threaded), bound to 127.0.0.1 on a random port; no new dependencies. The `App` object is a plain WSGI callable, so tests call it in-process.
- Security: loopback Host check (DNS-rebinding), per-run random token in a `<meta>` tag required as `X-Oresme-Token` on every POST, foreign `Origin` refused, strict CSP (`script-src 'self'`, no CDN; model-viewer is vendored), file serving confined to `export/`, `print/`, REPORT.md, PRINT.md with traversal checks, request size cap.
- Event stream: each create/edit/export/print runs in a background thread with a `Job` holding the `on_event` lines. The browser polls `/api/jobs/<id>?since=N` (1 s). SSE is a drop-in later; polling was chosen because it is trivial to test and proxy-proof.
- One job per project at a time (409 otherwise). Jobs are in-memory; project state is on disk (`.oresme/state.json`, `history/`), so a server restart loses only the live log.
- Reuses `config`, `detect`, `project.create/edit/open_in_app/list_projects`, `export.export_project` and the print3d tool; no logic is duplicated in the UI. Report parsing (`parse_report`) is best-effort over REPORT.md and the raw report is always one click away.
- No cloud, no telemetry, no update pings, no credential access: the only network use is whatever the user's own AI tool does.
