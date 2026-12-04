# Distribution plan

Principle: Oresme is a free local tool. No hosted inference, no accounts, no telemetry. Users bring a Claude Code/Codex subscription, their own API key, or Ollama.

## 1. Install paths (ordered by priority)
1. `pipx install oresme` / `uv tool install oresme` (core, dependency-light). Extras: `oresme[cad]` (build123d, trimesh, numpy, scipy, sympy), `oresme[sim]` (mujoco, pyspice), `oresme[firmware]`, `oresme[all]`. Then `oresme doctor` prints what is missing and how to install it (KiCad, ngspice, PrusaSlicer, FreeCAD, provider CLIs).
2. Homebrew tap `oresme/tap` (formula draft below). A formula installs the Python app in a venv and `depends_on "ngspice"`; KiCad/PrusaSlicer stay casks the user installs (`brew install --cask kicad prusaslicer`); doctor tells them.
3. Docker image `ghcr.io/<org>/oresme` (Dockerfile in repo, draft): CAD + ngspice + kicad-cli + PrusaSlicer headless. Use for CI, reproducible benchmarks and sandboxing; not the primary UX (no GUI, no host CLI auth).
4. From source: clone + `pip install -e .[dev,cad,sim]`.
5. Agent hosts (see [INTEGRATIONS.md](INTEGRATIONS.md)). The Python package is always installed first with the `mcp` extra
   (`uv tool install "oresme[mcp,cad]"`). The host integration only registers `oresme mcp` and ships the playbook text.
   - **Claude Code plugin:** distributed from this repository as a plugin marketplace. `.claude-plugin/marketplace.json` at the repo root
     (marketplace `oresme`) lists the plugin `oresme` with a relative source, `./integrations/claude-code`. Users run
     `/plugin marketplace add <owner>/oresme` and `/plugin install oresme@oresme`. Updates reach users when the plugin `version` in
     `integrations/claude-code/.claude-plugin/plugin.json` is bumped, so bump it with every tool release that changes tools or the
     skill. Check with `claude plugin validate .` and `claude plugin validate ./integrations/claude-code` (both in CI-able form).
     The plugin does not bundle Python: its `.mcp.json` runs `oresme` from PATH. Submitting to Anthropic's plugin directory is a later,
     separate step. ([marketplaces](https://code.claude.com/docs/en/plugin-marketplaces), [manifest](https://code.claude.com/docs/en/plugins-reference))
   - **Codex:** `codex mcp add oresme -- oresme mcp` plus `integrations/codex/AGENTS.md` and `integrations/codex/skills/oresme/`
     (users copy them into `~/.agents/skills/` or the repo's `.agents/skills/`). A Codex plugin package is deferred until the
     `.codex-plugin/plugin.json` schema is documented. Codex already reads `.claude-plugin/marketplace.json` as a legacy-compatible
     marketplace ([plugin packaging](https://developers.openai.com/plugins/build/plugins.md)).
   - `oresme setup claude|codex` prints the commands. `--apply` registers through the host CLI and is idempotent; Oresme never
     writes host config files itself.

Formula draft (`Formula/oresme.rb`):
```ruby
class Oresme < Formula
  include Language::Python::Virtualenv
  desc "Free, model-agnostic engineering agent for the physical world"
  homepage "https://example.org/oresme"   # TBD
  url "https://files.pythonhosted.org/packages/source/o/oresme/oresme-X.Y.Z.tar.gz"
  sha256 "TBD"
  license "TBD"
  depends_on "python@3.12"
  depends_on "ngspice"
  def install = virtualenv_install_with_resources
  test { system bin/"oresme", "doctor" }
end
```
Linux CI targets Ubuntu 24.04 with [KiCad 10 packages](https://www.kicad.org/download/details/ubuntu/).
Oresme finds `kicad-cli` on PATH and its symbols and footprints under `/usr/share/kicad`.
Desktop opening and native FreeCAD conversion still use macOS application paths. Windows is untested.
The wheel includes `oresme/knowledge`, and `oresme --version`, `--help`, and `doctor` run on a bare core install.
CI builds the wheel from the source distribution and smoke-tests it in a fresh environment.

## 2. Versioning and changelog
- SemVer for the tool. 0.x until the CLI and manifest schema stabilise; breaking changes allowed in minors but listed in CHANGELOG "Breaking".
- `CHANGELOG.md` (Keep a Changelog): Added/Changed/Fixed/Breaking. A PR touching behaviour edits it; release notes are generated from it.
- Separate version numbers: tool (`oresme`), manifest `schema`, harness (`harness_version` = tool version + content hash of `src/oresme/harness`), and each data pack.
- Tags `vX.Y.Z` trigger build + PyPI trusted publishing (OIDC, no stored tokens).

## 3. Release channels
- stable: tagged releases on PyPI/brew/Docker `:X.Y.Z` and `:latest`. Monthly cadence at most; patch releases for correctness bugs.
- nightly: `main` snapshot as PyPI pre-release / Docker `:nightly`, produced by scheduled CI only if the per-file test run is green. No promises.

## 4. Knowledge and data packs (versioned separately)
Packs: `oresme-data-actuators`, `-materials`, `-parts`, `-knowledge` (the markdown in `knowledge/`). Each is a directory or wheel with `pack.json` {name, version (CalVer YYYY.MM.N), schema, license, sources[]}. Each record: value, unit, `source` (URL/datasheet + retrieval date), `verified: true|false`. Anything unsourced or transcribed from memory carries `UNVERIFIED`, shown in reports and gallery; the harness refuses to rate a design "simulated" or higher on UNVERIFIED actuator torque/material strength without a visible warning. Tool declares the pack schema range it supports; `oresme doctor` reports pack versions. Packs update without a tool release.

## 5. Community contributions: design registry
A bundle (see docs/OUTPUTS.md) is the unit a registry holds. A registry is a git repo (or directory) of `designs/<id>/` each with `manifest.json`:
```json
{"schema":1,"id":"arm-2dof","title":"2-DOF arm","author":"name","license":"CC-BY-4.0",
 "evidence_class":"simulated","harness_version":"0.0.1","harness_hash":"abc1234",
 "gates_passed":["geometry","simulation"],"unproven":["fatigue","thermal"],"built":false,"measured":false}
```
Evidence classes: concept < modelled < simulated < bench-tested < field-proven. The validator (`oresme registry validate DIR`) rejects over-claiming: each class requires specific gates; bench-tested+ needs built and measured true; `unproven` must be non-empty. `oresme gallery build DIR --out OUT` makes a static, self-contained site tiered by class with NOT BUILT / NOT MEASURED badges and the harness stamp; rejected manifests are listed, not hidden. Bench-tested/field-proven claims need a linked test report (photos/data) reviewed by a maintainer. Checks and benchmarks come as PRs with a failing-then-passing test.

## 6. Reproducibility: frozen-source benchmark protocol
1. Freeze: task prompt, reference files, tool version + harness hash, model id and provider, seed/temperature, data pack versions, container image digest.
2. Run in the Docker image with a fixed budget (steps, tokens, wall time); record raw transcripts and outputs.
3. Score only with deterministic gates (no LLM judge for pass/fail); LLM-judged items are reported separately and labelled.
4. Publish the frozen bundle (manifest + hashes). Re-runs report variance; single runs are anecdotes. Model nondeterminism means "reproducible" = same gates on same artifacts, not same tokens.
5. Never edit a benchmark after seeing results; new versions get new ids.

## 7. Licensing and provenance of third-party references
- Do not redistribute third-party datasheets, CAD models or KiCad demo files (`lab/references/*` is gitignored and must stay out of releases). Store only facts (numbers) with a citation, plus links.
- Every shipped data record carries source + retrieval date. Contributions certify they have the right to submit (DCO sign-off).
- Dependencies: check licenses (build123d Apache-2.0, mujoco Apache-2.0, trimesh MIT; KiCad GPL, ngspice BSD, PrusaSlicer AGPL are invoked as external programs, never linked or bundled in the wheel; the Docker image redistributes them under their own licenses - ship their notices).
- [NOTICE](../NOTICE) records the split licensing. Code uses Apache-2.0, knowledge packs use CC-BY-4.0, and registry hardware defaults to CERN-OHL-P-2.0 unless its manifest declares another license.

## 8. Sustainability
- Cost model: tool is free; no servers required. Users pay their own model costs. Maintainer costs: GitHub (free for public), GHCR/PyPI (free), a static gallery on GitHub Pages (free). Domain optional.
- Token budget controls: every command has a step cap (`--max-steps`), per-run token/time budgets, provider-reported usage printed at the end, cheap-model default for drafts, and a hard stop at budget with a resumable state. Document typical cost per task class once measured.
- CI cost: per-file tests are CPU-only, ~minutes; heavy lab runs are scheduled/manual and never on PRs; CI never calls paid model APIs. Cache pip; cancel superseded runs.
- Maintenance burden: the real cost. Mitigate by keeping core small, data packs separate, pinning external tool versions in the Docker image and failing doctor loudly on unsupported versions, no promise of SLA, a CONTRIBUTING with narrow scope, and a bus-factor note (document how to release). Triage policy: bug reports need `oresme doctor` output.
- Funding (optional later): GitHub Sponsors / Open Collective; never gate features.

## 9. Security: running agent-authored code
Agent-authored Python (CAD scripts, sims) is arbitrary code. Policy:
- Default: run in a subprocess with a temp project dir cwd, scrubbed environment (no API keys, no SSH/cloud creds), wall-clock and memory limits (ulimit / timeout), and no write outside the project dir by convention.
- Strong mode: `--sandbox docker`: container with `--network none --read-only` + project dir mount only, non-root user, no host credentials mounted. Recommended for untrusted prompts, registry designs, and benchmarks. Plumbing exists: `oresme new/edit --sandbox none|docker` sets `ORESME_SANDBOX`; `tools/cad.py` then runs the CAD worker through `oresme.sandbox` (scrubbed env; `docker run --network none --read-only --cap-drop ALL --user uid:gid`, project dir mounted at /work, image `oresme:local` built from the Dockerfile). The command line and env scrubbing are unit-tested; launching a real container is NOT tested (no daemon in CI), and only the CAD worker is routed so far (export/sim/KiCad subprocesses are not).
- macOS native: optional `sandbox-exec` profile denying network and writes outside project. Not a security boundary against a determined attacker; say so.
- Never auto-run code from registry downloads; the registry holds data (manifest, models), and any scripts are shown and require confirmation.
- Local web UI binds 127.0.0.1 only (already the case). Provider credentials stay in the provider's own CLI/keychain; Oresme stores none.
- Supply chain: PyPI trusted publishing, pinned CI actions, lockfile for the Docker build, `pip-audit` in nightly.

## 10. What ships: `src/` vs `lab/`
- Ships (wheel): `src/oresme`, `knowledge/` bundled as `oresme/knowledge`, and the local app's HTML, CSS and viewer JavaScript.
- Does not ship: `lab/` (experiments, prompts, run dirs, showcases, references with third-party files), `benchmarks/` (published as a frozen bundle, not in the wheel), `docs/` internals (docs site separate), `tests/` (sdist only).
- Rule: nothing in `src/` may import from `lab/`. `src/oresme/lab` is the CLI lab runner and does ship; it must not depend on `lab/` content. Generalised lab scripts (e.g. `lab/build_showcase3.py`) are superseded by `oresme gallery build`.

## 11. Open decisions
Project/PyPI name availability (`oresme`), GitHub repository and Pages domain, whether `knowledge/` becomes a pack at 1.0, and Windows support level.
