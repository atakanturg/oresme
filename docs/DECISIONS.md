# Distribution decisions (chosen for scale and speed)

| Decision | Choice | Why |
|---|---|---|
| Code license | Apache-2.0 | Permissive with a patent grant; lowest adoption friction. |
| Data packs (`knowledge/`) | CC-BY-4.0 | Attribution keeps provenance with the data. |
| Hardware designs in the registry | CERN-OHL-P-2.0 | Permissive hardware licence; bundles default to this once chosen. |
| Source hosting | GitHub, code and docs only | Repo stays small and clones fast; no binary exports tracked. |
| Large bundles (STEP/GLB/3MF, ~458 MB) | GitHub Releases assets, one archive per design, indexed by `registry/index.json` | No LFS bandwidth quota, resumable downloads, CDN-backed. Git LFS rejected: quota and cost grow with every clone. |
| Showcase | Static site on GitHub Pages, GLB loaded lazily from release assets (not base64 inlined) | Pages stay under ~1 MB each; inlined data URIs (up to 18 MB a page) are only for offline `file://` builds. |
| Docker image | GHCR (`ghcr.io/<org>/oresme`) | Same auth and permissions as the repo, free for public images. |
| Packs | `knowledge/` versioned separately from code before 1.0 | Data can be corrected without a code release. |
| Platforms | macOS and Linux supported, Windows best-effort via Docker | Tool paths are macOS-only today; Docker covers Windows without a port. |
| Name | `oresme` pending an availability check on PyPI, brew and GitHub | Cannot be verified offline. |

Open follow-ups: switch the Pages gallery to lazy GLB loading, and complete the name check.
