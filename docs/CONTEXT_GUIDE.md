# ADS Context Guide (`v0.6.0a1`)

## Single-Action `Copy for AI` Workflow

1. Select one or more schematic instances, layout shapes, workspace tree items (native multi-select supported), or DDS views inside Keysight ADS.
2. Right-click (or open the DE/DDS menu) and click **`Copy for AI`**.
   - The addon atomically writes a full `eda.context-ref/v1` record (including `cellview_fingerprint`, ADS version, hostname, and session binding) to `~/.ads-agent/contexts/<id>.json`.
   - Your clipboard receives one short, human-readable Markdown link (default `EDA_COPY_LINK_FORMAT=mcp-resource`; also supports `eda` or `at`):

```markdown
[ADS · LNA_Stage1 · R1,C2](mcp-resource://eda-bridge-runtime/eda%3A%2F%2Fc%2F7f3a9c)
```

3. Paste one or more links — even mixing ADS with remote SSH HFSS/AEDT windows — directly into your AI agent chat box:

![Mixing local ADS and remote HFSS as native inline capsules in DeepSeek Harness](assets/readme/v05-dsh-inline-chips.png)

4. Or trigger native **`@`** pickers in **Codex Desktop App** (`@` → `EDA Bridge Runtime`), **DeepSeek Harness** (`@`), **Claude Code CLI** / **Gemini CLI** / **OpenCode CLI** (`@`), or **VS Code Native Chat** (`Add Context → MCP Resources`) to pick recent captures (`eda://c/<id>`) and active live sessions (`eda://live/<conn>`):

| Codex Desktop App (`@` → `EDA Bridge Runtime`) | DeepSeek Harness (`@`) |
| :---: | :---: |
| ![Codex Desktop App two-step @ picker](assets/readme/v05-codex-at-picker.png) | ![DeepSeek Harness @ picker](assets/readme/v05-dsh-at-picker.png) |

## Verified Client Behavior

| Client | `@` / Picker | `Ctrl+V` Paste of `[Label](mcp-resource://…)` |
| :--- | :--- | :--- |
| **Codex Desktop App & Codex VS Code** | Two-step `@` → `EDA Bridge Runtime` inserts clickable `resourceMention` cards (`openai/mentions`) on Windows, macOS, and Linux | Auto-collapses into clickable `resourceMention` cards from local ADS (`QMimeData` HTML + `text/plain`; opt-out `EDA_COPY_HTML=0`), `/ui` `COPY`, or `--mirror-remote-clipboard`. Over remote desktop (`mstsc`/RDP/VNC), plain `Ctrl+V` forwards text only (still resolved cleanly by `eda.context`), or use `@` → `EDA Bridge Runtime` (newest capture on top) for a card |
| **DeepSeek Harness (`0.2.2-rc.5+`)** | One-step `@` lists top `EDA` section (captures + live sessions) | Auto-collapses immediately into blue inline chips (`ReferenceChipNode`) |
| **Claude Code CLI / Gemini CLI / OpenCode CLI** | `@` completes live MCP Resources (`list_changed` refresh); OpenCode renders TUI `extmark` badges | Plain text (`eda.context`); set `EDA_COPY_LINK_FORMAT=at` for `@server:uri` auto-read paste in Claude Code / Gemini CLI |
| **VS Code Native Chat** | `Add Context → MCP Resources` pill + `/mcp.eda-bridge-runtime.*` prompts | Plain text; resolved cleanly by `eda.context` |
| **Codex CLI / Antigravity / Cursor / Plain MCP** | Standard 5 MCP tools + `read_mcp_resource` | Plain text; resolved cleanly by `eda.context` |
