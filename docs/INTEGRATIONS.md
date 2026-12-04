# Using Oresme from Claude Code, Codex and other MCP hosts

Oresme ships an MCP server, `oresme mcp`. With it, the agent you already use (Claude Code, Codex CLI, Cursor or any other MCP client) drives
Oresme's deterministic engineering tools from inside its own UI. The host model writes the design. Oresme measures it, keeps the measurement
ledger, and decides delivery. The standalone runner (`oresme new`, Ollama, the lab benchmarks) is unchanged.

## 1. Install Oresme with the MCP extra

```sh
uv tool install "oresme[mcp,cad]"        # or: pipx install "oresme[mcp,cad]"
# from a clone:  uv tool install -e ".[mcp,cad]"     (or pip install -e ".[mcp,cad]" into a venv)
oresme doctor                            # optional tools: KiCad, ngspice, PrusaSlicer
```

`oresme[mcp]` adds the [Python MCP SDK](https://py.sdk.modelcontextprotocol.io/) v2. The server uses `mcp.server.mcpserver.MCPServer`,
which v2 renamed from FastMCP ([migration guide](https://py.sdk.modelcontextprotocol.io/v2/migration/)), over the stdio transport.
Check the server by hand with `oresme mcp --help`. The host starts the server itself; you do not run it.

The integration commands are printed by:

```sh
oresme setup claude      # prints the plugin and `claude mcp add` commands; changes nothing
oresme setup codex       # prints the `codex mcp add` command and the skill/AGENTS.md copy commands
oresme setup claude --apply [--scope user|project|local]   # registers through `claude mcp add`; no-op if `oresme` exists
oresme setup codex --apply                                 # registers through `codex mcp add`; no-op if `oresme` exists
```

Oresme never edits host configuration without `--apply`. When you pass it, Oresme calls the host's own CLI and does not write the host's config files.

## 2. Claude Code

### Plugin (recommended): MCP server, playbook skill and commands

In a Claude Code session:

```
/plugin marketplace add atakanturg/oresme
/plugin install oresme@oresme
```

From a local clone, use `/plugin marketplace add /path/to/oresme`. From the shell, run `claude plugin marketplace add atakanturg/oresme` and then
`claude plugin install oresme@oresme`.

The repository root holds the marketplace catalog, `.claude-plugin/marketplace.json`. It lists one plugin, `oresme`, with
`"source": "./integrations/claude-code"`. The plugin contains:

| File | Purpose |
| --- | --- |
| `integrations/claude-code/.claude-plugin/plugin.json` | manifest (name `oresme`) |
| `integrations/claude-code/.mcp.json` | starts `oresme mcp` (`oresme` must be on PATH) |
| `integrations/claude-code/skills/oresme/SKILL.md` | the playbook: spec, concept matrix (3 or more alternatives), hand-calc backers, weakest-link review, evidence classes, always `finish` |
| `integrations/claude-code/commands/new.md`, `status.md` | `/oresme:new <request>` and `/oresme:status [project]` |

Plugin components are namespaced: the commands are `/oresme:new` and `/oresme:status`, and the tools appear as `mcp__plugin_oresme_oresme__<tool>`.
Claude Code exports `CLAUDE_PROJECT_DIR` to plugin MCP servers, and Oresme creates new projects under that directory.

Run `claude plugin validate ./integrations/claude-code` and `claude plugin validate .` to check the plugin and the marketplace. Both pass as of
Claude Code 2.1.333.

Format references: [plugin manifest](https://code.claude.com/docs/en/plugins-reference) (`.claude-plugin/plugin.json`, standard layout,
`.mcp.json`, `${CLAUDE_PLUGIN_ROOT}`/`${CLAUDE_PROJECT_DIR}`), [components](https://code.claude.com/docs/en/plugins/components.md)
(skills, commands, hooks, MCP servers and their names), and [marketplaces](https://code.claude.com/docs/en/plugin-marketplaces)
(`.claude-plugin/marketplace.json`, relative `source`, `/plugin marketplace add`, `/plugin install name@marketplace`).

### MCP server only

```sh
claude mcp add --transport stdio --scope user oresme -- "$(which oresme)" mcp
```

See [Claude Code MCP](https://code.claude.com/docs/en/mcp.md) (`claude mcp add [options] <name> -- <command> [args...]`; scopes
`local`, `project`, `user`). Without the plugin you get the tools, resources and prompts (`/mcp__oresme__design`) but not the skill. The server's
`instructions` and the `oresme://playbook` resource carry the same method.

## 3. Codex CLI

```sh
codex mcp add oresme -- "$(which oresme)" mcp
```

You can also merge `integrations/codex/config.toml` into `~/.codex/config.toml`, or into a trusted project's `.codex/config.toml`:

```toml
[mcp_servers.oresme]
command = "oresme"
args = ["mcp"]
startup_timeout_sec = 30
tool_timeout_sec = 900   # FEA/meshing/slicing can exceed the 60 s default
```

Raise `tool_timeout_sec` for any setup. A long FEA run otherwise times out on the Codex side, although the server finishes the work.

The playbook comes in two forms:
- **AGENTS.md:** copy or merge `integrations/codex/AGENTS.md` into your project's `AGENTS.md`.
- **Skill:** `mkdir -p ~/.agents/skills && cp -R integrations/codex/skills/oresme ~/.agents/skills/`, or put it under a repo's
  `.agents/skills/`. Codex skills are folders with a `SKILL.md` whose frontmatter has `name` and `description`.

Format references: [Codex MCP](https://developers.openai.com/codex/mcp), which redirects to `learn.chatgpt.com/docs/extend/mcp`
(`[mcp_servers.<name>]` with `command`, `args`, `env`, `cwd`, `startup_timeout_sec`, `tool_timeout_sec`, `enabled_tools`; and
`codex mcp add <name> -- <command>`), [Codex skills](https://developers.openai.com/codex/skills), which redirects to `learn.chatgpt.com/docs/build-skills`
(`$REPO_ROOT/.agents/skills`, `$HOME/.agents/skills`), and [plugin packaging](https://developers.openai.com/plugins/build/plugins.md).

A Codex *plugin* (`.codex-plugin/plugin.json`) is not shipped yet. The official page documents the marketplace locations, including the
legacy-compatible `.claude-plugin/marketplace.json`, and `codex plugin marketplace add owner/repo`. It does not give a complete
`.codex-plugin/plugin.json` schema or a CLI install command, so the verified path for Codex is MCP plus skill plus AGENTS.md.

## 4. Other MCP clients (Cursor, Claude Desktop, ...)

Any client that launches stdio servers works with the same command. Cursor (`~/.cursor/mcp.json` or `.cursor/mcp.json`):

```json
{ "mcpServers": { "oresme": { "command": "/absolute/path/to/oresme", "args": ["mcp", "--root", "/path/for/projects"] } } }
```

Use an absolute command path, because GUI apps often do not inherit your shell PATH. Use `--root`, because GUI clients often start servers in `/` or `$HOME`. Projects
are created under the root unless a tool call passes an absolute `project` path. This entry follows the generic `mcpServers` shape and was
not tested in Cursor.

## 5. What the server exposes

- **Project tools:** `new_project` (request + spec JSON creates BRIEF.md, the spec and an empty ledger), `open_project`, `status`, `render`
  (PNG paths for visual review), and `finish`.
- **Engineering tools:** every tool of the built-in agent (`set_design`, `build`, `verify`, `tune`, `calc`, `fea`, `modal`, `thermal`,
  `buckle`, `print_check`, `orient`, `slice`, `mfg_check`, `machine_check`, `mechanism_check`, `frame_check`, `robot_check`, `size_motor`,
  `fit`, `stackup`, `compare_materials`, `detail_check`, `concept`, `backer`, `weakest`, and for electronics `set_circuit`, `erc`, `simulate`,
  `claim`, `xcheck`, `worst_case`, `monte_carlo`, `temp_sweep`, `loop_gain`, `layout`). These are generated from `agent/tools.py` and
  `agent/etools.py`, with the same arguments, documentation and code path. Every tool takes an optional `project` argument.
- **Resources:** `oresme://playbook`, `oresme://spec-format` (spec schema and every measurable metric), `oresme://tools`, and
  `oresme://knowledge/<pack>` (the `knowledge/` packs).
- **Prompts:** `design(request)` and `review(project)`.

A project folder has the same layout `oresme new` produces, so `oresme list/open/export/print/testplan` work on it:
`BRIEF.md` and `.oresme/state.json`, the signed `.oresme/mcp_state.json` (spec, design and ledger), the work directory `.oresme/runs/mcp/`
(builds, analyses, `history.jsonl`), and after a passing `finish` the native files plus `REPORT.md` and `TEST_PLAN.md`.

## 6. Trust model

The host model drives, and the gates are enforced server-side.

- **Measurements:** the model never supplies one. Only the tools write the ledger, through the same `BaseBox.call` code path as the
  standalone runner. No MCP tool accepts a measured value. Each entry carries the hash of the design that produced it, so changing the design
  makes old measurements stale.
- **Gate:** `finish` runs the real gate on the server (requirements, hard process rules, playbook artifacts and the appearance gate). It
  returns an error result listing the failing gates. It writes and installs deliverables only after the gate passes and the delivery report
  agrees.
- **Spec authorship:** the host model writes the spec from the user's request. That is the main difference from `oresme new`, where
  Oresme's own spec step writes it. The spec passes through the same validator (`harness/spec.specify_project`): unknown metrics become
  manual checks, and cases are checked. Harness defaults for matched object classes are added, `is_valid == 1` is always required, and the
  playbook is on by default. Revising the spec needs an explicit `new_project(replace=true)`. Each revision (removed, changed and added
  requirement ids) is recorded and printed in REPORT.md under "Spec provenance (MCP)". The report is honest about who chose the
  requirements, but nothing stops a host from proposing weak ones. Review the spec as you would a colleague's.
- **State integrity:** the ledger lives in a file HMAC-signed with a per-user key (`~/.config/oresme/mcp.key`). A file edited outside
  Oresme is refused on load. This detects casual tampering. It is not a security boundary against a local agent that can read the key and
  run code.
- **Agent-authored code:** CAD scripts and circuits run in subprocesses as before, with the same `--sandbox` options through
  `ORESME_SANDBOX`. The host's own file and shell tools are outside Oresme's control.

## 7. Limits

- Host tool timeouts: Codex defaults to 60 s per tool, so raise `tool_timeout_sec`. In Claude Code, stdio tool calls have no per-request
  timer (`MCP_TOOL_TIMEOUT` defaults to about 28 hours). Calls still running after 2 minutes move to a background task
  (`CLAUDE_CODE_MCP_AUTO_BACKGROUND_MS`). See [env vars](https://code.claude.com/docs/en/env-vars.md). FEA on fine meshes and real slicing can take minutes.
- Server state is per process. Two host sessions working on the same project folder at once are not coordinated. The last save wins, and
  the signature still guards against outside edits.
- `ask_user` is not exposed, because the host asks its user directly.
- `render` needs the `cad` extra. Studio renders need VTK/OpenGL (pyvista), with a matplotlib/trimesh fallback.
- Electronics projects are free-form: behaviour is gated through `claim` plus simulation, ERC and netlist checks, as in `oresme new`.
- The plugin's `.mcp.json` runs `oresme` from PATH. If the host cannot find it, register the MCP server with an absolute path (option B
  above) or run `oresme setup claude`.
- Passing gates is not proof of safety or compliance. See each REPORT.md.
