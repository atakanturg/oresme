# Oresme quickstart

Oresme uses an AI tool you already have (Claude Code, Codex CLI or a local Ollama).
It never reads or stores your credentials, only non-secret preferences.

## 1. Install
    git clone <repo> oresme && cd oresme
    python3 -m venv .venv && .venv/bin/pip install -e ".[cad,dev]"
    # optional: put .venv/bin on your PATH, or call .venv/bin/oresme

One step from a clone: `sh scripts/install.sh` (uses uv, else pipx, else a private venv in `~/.oresme`; installs the `cad` extra by default; `ORESME_EXTRAS=""` gives a bare install). A bare install supports `oresme --version` and `oresme doctor`; other commands print a message asking for `pip install "oresme[cad]"` instead of a traceback.

Also install KiCad (ERC/DRC, Gerbers), FreeCAD (opens `design.FCStd`) and ngspice (`brew install ngspice`).
PrusaSlicer is optional; without it, `print` gives estimates labelled "assumed".

## 2. Link your AI
    oresme setup            # detects claude / codex / ollama, saves ~/.config/oresme/config.toml
    oresme doctor           # pass/fail table with a fix hint for anything missing

Non-interactive: `oresme setup --provider codex`.

## 3. Make something
    oresme new "a 60 mm L-bracket, 3 mm thick, two M4 holes, PLA"
    oresme new "an LED indicator on 5 V with a series resistor for about 15 mA"
    oresme plan "a phone stand that folds flat"    # writes BRIEF.md only: requirements, assumptions, questions

### Not sure how to phrase it? Use the coach
    oresme coach "i need a shelf bracket"                 # prints the <=5 most valuable questions (why it matters, trade-off, default)
    oresme coach "i need a shelf bracket" --defaults      # accept all defaults -> BRIEF + a reusable "ideal prompt"
    oresme coach "..." --answers answers.json --out ./b   # answers.json: {"load": "15 kg", "process": "PETG"}; writes BRIEF.md, IDEAL_PROMPT.txt
    oresme new "a humanoid robot" --coach                 # ask first, then build from the refined prompt
Questions are chosen and ranked by code (load, power, process, environment, size, mounting, ... and for robots: DOF, actuators, walking vs
articulation-only scope), skipping what your prompt already says; an AI may only re-word them (`--rephrase`). Accepted defaults are labelled
`domain_default` or `inferred` in the brief, never `user_stated`. For humanoid/legged/arm requests the coach prints SCOPE LIMITS (for example: no
walking/balance simulation). `--coach` is on by default at an interactive terminal and in the web app, off otherwise; `--no-coach` disables it.
Score any prompt with `oresme.harness.prompt_quality.prompt_quality(text)`; phrasing experiment: `lab/phrasing_experiment.py`.

Options: `--plan ask|auto|off` (intent preflight), `--variants N` (compare N concepts by measured metrics),
`--decompose` (one project per subsystem), `--discipline mechanical|electronics`, `--no-open`.

Projects land in `~/Oresme/<name>/` (change with `--projects-dir`; pick a folder that is not a source repo).
- Mechanical: `design.FCStd`, `design.step`, `design.py` + `params.json`, `REPORT.md`.
- Electronics: `<name>.kicad_pro` + `.kicad_sch` (opens in KiCad), `design.json`, `REPORT.md`.

`REPORT.md` lists what the harness VERIFIED and what is still unproven. Read it before you rely on the design.

## 4. Change it
    oresme edit <name> "make the wall 3 mm thicker"

You can edit files by hand at any time. On the next `edit`, Oresme notices the files you changed and archives every
replaced file in `history/<timestamp>/`:
- `design.py` / `design.json`: your version is the starting point.
- KiCad: save the `.kicad_sch`; `design.json` is rebuilt from KiCad's netlist (supported parts only; an unsupported
  part gives a clear message and the edit continues from `design.json`).
- FreeCAD: save `design.FCStd` or re-export `design.step`; that geometry becomes the base. The project is then no
  longer purely parametric.

When an edit installs a revision, Oresme moves the previous `export/`, `print/`, and `PRINT.md` into
`history/<timestamp>/`. Run `oresme export` or `oresme print` to generate files for the updated design. If native FreeCAD
conversion fails, `oresme open` uses the new STEP and the previous FreeCAD file stays in history.

Needs that no tool can measure (e.g. "easy to carry") are listed under "Manual checks (not verified by software)".
If nothing you asked for is measurable, VERIFIED only means a valid solid.

## 5. Export
    oresme export <name> --out ~/Desktop/exports
Writes STEP, IGES, STL, 3MF, DXF or, for electronics, KiCad files, netlist, PDF and BOM.
- Fusion 360, SolidWorks, Onshape, Inventor: import the STEP. Feature trees, parameters and GD&T do not survive STEP.
- Altium: give it the KiCad project, Gerbers and the board STEP (Altium's native files are not read here).
- Slicers: 3MF or STL.

## 6. Print
    oresme print <name> --layer-height 0.2 --infill 0.15
Runs the orientation search and checks, slices with PrusaSlicer if installed, and writes `print/` and `PRINT.md`.

## 7. Web app and gallery
    oresme ui               # local app on 127.0.0.1 with a random port; --no-open to skip the browser
    oresme gallery          # browsable HTML page of all projects (default ~/Oresme-gallery)

## Other commands
    oresme list             # your projects
    oresme open <name>      # reopen in FreeCAD / KiCad
    oresme review <name>    # design checklist and follow-up prompts -> REVIEW.md
