# Release checklist: first public 0.1.0

Nothing here publishes. Steps marked OWNER need a decision or an action only the repository owner can take.
Results in the "Dry run" column were recorded on 2026-11-21 against the working tree (version still 0.0.1).

## 1. Decisions (OWNER)

| Decision | Where it lands | State |
|---|---|---|
| Make the GitHub repository public | repo settings | open |
| PyPI project name (`oresme` may be taken; check before tagging) | `pyproject.toml` `name`, install docs | open |
| `REPO_URL` (public source URL) | `site/config.js` (`REPO_URL: ''` today; the smoke test checks it) | open |
| `INSTALL_URL` for `curl -fsSL <INSTALL_URL> \| sh` | `site/config.js`, README, `scripts/install.sh` header | open, no `INSTALL_URL` key exists yet |
| `ORESME_REPO_URL` default for a one-line install | `scripts/install.sh` (only used when run outside a clone) | open |
| GitHub Pages: set repo variable `ORESME_SITE_URL` to the Pages origin | repo variables; `pages.yml` fails fast if unset or different | open |
| Licence set (Apache-2.0 code, CC-BY-4.0 docs/designs, CERN-OHL-P-2.0 hardware) confirmed | `LICENSE`, `LICENSES/`, `NOTICE` | files present, owner to confirm |
| The registry designs are labelled modelled/simulated only (none built or measured) | `registry/*/manifest.json` | confirm the wording on the site |

## 2. Version and changelog

1. Version lives in two places: `pyproject.toml` (`version`) and `src/oresme/__init__.py` (`__version__`). Bump both to `0.1.0` in one commit.
2. Cut `CHANGELOG.md`: rename `## Unreleased` to `## 0.1.0 - <date>`, add an empty `## Unreleased` above it. The Unreleased list is long and mixes site, harness and PCB items; group it (Harness, PCB, CLI/install, Site, Registry) when cutting.
3. Tag `v0.1.0` only after every step below is green.

## 3. Checks (non-publishing)

Run from the repo root. Use `.venv/bin/python -m pytest <file>` one file at a time (the single-process suite segfaults in the FEA tests).

| # | Step | Command | Dry run result |
|---|---|---|---|
| 1 | Per-file tests | `for f in tests/test_*.py; do .venv/bin/python -m pytest -q $f; done` | see section 4 |
| 2 | Licence files present | `ls LICENSE NOTICE LICENSES/` | present (LICENSE, NOTICE, CC-BY-4.0.md, CERN-OHL-P-2.0.md); all four land in the wheel under `dist-info/licenses` |
| 3 | Build sdist and wheel | `uv build --out-dir <scratch>` | OK, see section 5 |
| 4 | `pip install .` in a clean venv, clean HOME | `python3 -m venv v && v/bin/pip install .` | OK; `oresme --version` prints `oresme 0.0.1`; `oresme doctor` runs (reports the missing extras with fix hints); other commands print the `oresme[cad]` hint rather than a traceback; `oresme.knowledge_dir()` holds 6 files |
| 5 | `scripts/install.sh`, uv path | `HOME=<tmp> ORESME_EXTRAS="" ORESME_NO_SETUP=1 sh scripts/install.sh` | OK, `--version` works |
| 6 | `scripts/install.sh`, venv fallback | same with `ORESME_INSTALLER=venv ORESME_HOME=<tmp>/o` | OK, shim in `~/.local/bin`, `doctor` runs |
| 7 | Full install (`cad` extra) | `sh scripts/install.sh` with default extras | NOT RUN (large download); run once on a clean machine before tagging |
| 8 | `oresme setup` | interactive | NOT RUN (needs a terminal and a provider login) |
| 9 | Registry validate | `python -m oresme.cli registry validate registry` | 13 valid, 0 invalid |
| 10 | Release assets | `python scripts/make_release_assets.py --registry <copy> --out <scratch>` | 13 archives + index.json (run on a copy so `registry/index.json` is not rewritten) |
| 11 | Site release build | `python scripts/build_site_release.py --out <scratch> --site-url https://atakanturg.github.io/oresme-docs/` | Built and validated 414 files |
| 12 | Site smoke | `PW_DIR=<dir with playwright-core@1.65.0> CHROME=<chrome> SITE_ROOT=<release dir> node scripts/site_smoke.mjs` | PASS (file and http at 1440/1280/390/320 px, plus motion, Lenis navigation, docs and reduced motion). `site_smoke.mjs` already starts its own http server; it now ignores only the known `file://` font CORS console error (Chrome blocks file:// font loads, the page falls back to system fonts) and stays strict for http. Re-run locally against a fresh `build_site_release.py` output, matching the Pages workflow's build and smoke steps |
| 13 | Site layout | `node scripts/site_layout.mjs` | 196 checks, layout ok |
| 14 | Site SEO and crawl | `node scripts/site_seo.mjs <release dir>` | 18 pages, 94 internal links, 484 checks, seo ok; home first load 2.54 MB, release 7.8 MB |
| 15 | Site perf (4x CPU throttle) | `node scripts/site_perf.mjs` | perf ok (no long tasks, worst frame 33 ms). Measured while the test sweep ran, so treat as conservative |
| 16 | Site luminance and token checks | `site_lum.mjs`, `site_tokens.mjs` | RETIRED (stale, in no workflow). Copies are in `lab/site_frames_archive/scripts/`; the originals in `scripts/` still exist because the delete/move was refused in this session: remove them (and the mention in `docs/SITE-PLAN.md`) when ready |
| 17 | Pages workflow dry run | parse `.github/workflows/pages.yml`; run its steps locally | YAML parses (jobs: build, deploy). Steps 11 to 12 reproduce its build and smoke jobs. It is `workflow_dispatch` only, default branch only, and needs `vars.ORESME_SITE_URL` equal to the configured Pages origin |
| 18 | CI workflow | `.github/workflows/ci.yml` | YAML parses (jobs: tests, package, site-release, nightly); package job runs `--no-deps` wheel install and asserts `knowledge/printing.md` |

## 4. Test sweep (per file)

70 of 70 files pass, 0 failures, no timeouts (slowest: `test_complex_humanoid` about 5 min, FEA files run one process each).

| File | Result | Time |
|---|---|---|
| test_actuators_robot.py | pass, 10 passed | 3s |
| test_agent_report.py | pass, 5 passed | 1s |
| test_agent.py | pass, 7 passed | 51s |
| test_app_config.py | pass, 5 passed | 0s |
| test_app_project.py | pass, 13 passed | 34s |
| test_app_readback.py | pass, 16 passed | 33s |
| test_app_ui.py | pass, 13 passed | 21s |
| test_assembly_mates.py | pass, 12 passed | 17s |
| test_assembly_motion.py | pass, 8 passed | 37s |
| test_assembly.py | pass, 3 passed | 12s |
| test_auto_verify.py | pass, 3 passed | 4s |
| test_balance.py | pass, 9 passed | 0s |
| test_bundle.py | pass, 6 passed | 1s |
| test_cad.py | pass, 5 passed | 6s |
| test_calc.py | pass, 5 passed | 1s |
| test_calibration.py | pass, 9 passed | 0s |
| test_circ1.py | pass, 13 passed | 4s |
| test_cli_help.py | pass, 3 passed | 1s |
| test_coach.py | pass, 10 passed | 0s |
| test_codex_usage.py | pass, 7 passed | 0s |
| test_compact_agent.py | pass, 4 passed | 7s |
| test_compact_docs.py | pass, 2 passed | 0s |
| test_complex_humanoid.py | pass, 11 passed | 316s |
| test_defaults_new.py | pass, 7 passed | 0s |
| test_detail.py | pass, 10 passed | 17s |
| test_dfm.py | pass, 3 passed | 7s |
| test_electronics.py | pass, 10 passed | 8s |
| test_export.py | pass, 2 passed | 16s |
| test_fea.py | pass, 8 passed | 24s |
| test_features.py | pass, 3 passed | 20s |
| test_fits.py | pass, 6 passed | 2s |
| test_frames.py | pass, 19 passed | 81s |
| test_functional_circuits.py | pass, 1 passed | 27s |
| test_functional_print.py | pass, 7 passed | 15s |
| test_harness.py | pass, 5 passed | 0s |
| test_hbridge_truth.py | pass, 2 passed | 4s |
| test_humanoid_unified.py | pass, 5 passed | 3s |
| test_intent.py | pass, 26 passed | 12s |
| test_joints.py | pass, 13 passed | 8s |
| test_lab.py | pass, 4 passed | 6s |
| test_lowtier_runner.py | pass, 9 passed | 1s |
| test_machine.py | pass, 27 passed | 1s |
| test_materials.py | pass, 8 passed | 42s |
| test_mech_demos.py | pass, 2 passed | 13s |
| test_mech_library.py | pass, 21 passed | 1s |
| test_mfg.py | pass, 13 passed | 9s |
| test_modal_thermal.py | pass, 5 passed | 12s |
| test_motion_metrics.py | pass, 22 passed | 12s |
| test_motion.py | pass, 2 passed | 15s |
| test_organic.py | pass, 9 passed | 22s |
| test_packaging.py | pass, 2 passed | 0s |
| test_parts.py | pass, 13 passed | 40s |
| test_pcb.py | pass, 26 passed | 52s |
| test_pcbaudit.py | pass, 7 passed | 2s |
| test_pincheck.py | pass, 13 passed | 0s |
| test_pipeline.py | pass, 4 passed | 25s |
| test_playbook.py | pass, 17 passed | 0s |
| test_power.py | pass, 11 passed | 45s |
| test_print3d.py | pass, 19 passed | 15s |
| test_probes.py | pass, 10 passed | 34s |
| test_registry_concurrency.py | pass, 6 passed | 0s |
| test_registry.py | pass, 4 passed | 0s |
| test_release_assets.py | pass, 2 passed | 1s |
| test_review_tools.py | pass, 10 passed | 2s |
| test_sandbox.py | pass, 5 passed | 0s |
| test_spice.py | pass, 3 passed | 1s |
| test_tendon_check.py | pass, 3 passed | 0s |
| test_tierb.py | pass, 4 passed | 19s |
| test_tune.py | pass, 4 passed | 11s |
| test_visual_review.py | pass, 6 passed | 9s |


## 5. Package contents (sdist and wheel, built into a scratch dir)

- Wheel `oresme-0.0.1-py3-none-any.whl`: 138 files, about 0.9 MB compressed. `oresme/knowledge/` is included (6 files). Licence files are included in `dist-info/licenses`. No `lab/` directory of project data (the `oresme/lab/` entries are the three small Python modules of the in-package lab tooling). Largest file is the vendored `model-viewer.min.js` (913 KB). No `.env`, key, credential or other secret-looking files. No large binaries.
- sdist: FIXED during this dry run. The `include` list in `pyproject.toml` used bare names, which hatch matches at any depth, so the sdist also carried `site/docs`, `lab/**/docs` READMEs and `registry/`. It now uses rooted patterns (`/src`, `/knowledge`, `/tests`, `/docs`, `/LICENSES`, `/LICENSE`, `/NOTICE`, ...). The sdist now holds 225 files (3.4 MB): `src`, `tests`, `docs`, `knowledge`, licences, README, CHANGELOG, pyproject. No `site/`, `lab/`, `registry/`.
- `.gitignore` is listed in the sdist (1 byte); harmless.

## 6. Publish steps (OWNER, after everything above is green)

1. Bump version, cut the changelog, commit, tag `v0.1.0`.
2. Make the repository public; set `ORESME_SITE_URL`; set `REPO_URL`/`INSTALL_URL` in `site/config.js`; rebuild `site/app.js` bundle if the config is bundled (`node scripts/bundle_site.mjs`, then confirm no diff).
3. Run the Pages workflow manually from the default branch.
4. Upload the release archives and `index.json` from `scripts/make_release_assets.py` to the GitHub release.
5. `uv build` and upload to PyPI (only if the name is secured).

## 7. Open issues found by this dry run

- A. FIXED: `site_smoke.mjs` ignores the known file:// font CORS error only.
- B. PARTLY DONE: archived copies made; delete `scripts/site_lum.mjs` and `scripts/site_tokens.mjs` by hand.
- C. NOT DONE: `site/config.js` has `REPO_URL: ''` and `INSTALL_COMMAND: ''` but no `INSTALL_URL`. I did not edit `site/` (standing instruction); add `INSTALL_URL: ''` there with a comment, then set both when the source is public.
- D. The full `cad`-extra install and `oresme setup` were not exercised here.
