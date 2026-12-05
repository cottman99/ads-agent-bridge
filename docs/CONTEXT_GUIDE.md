# ADS Context Guide (`v0.5.0a1`)

## Single-Action `Copy for AI` Workflow

1. Select one or more schematic instances, layout shapes, workspace tree items (native multi-select supported), or DDS views inside Keysight ADS.
2. Right-click (or open the DE/DDS menu) and click **`Copy for AI`**.
   - The addon atomically writes a full `eda.context-ref/v1` record (including `cellview_fingerprint`, ADS version, hostname, and session binding) to `~/.ads-agent/contexts/<id>.json`.
   - Your clipboard receives one short, human-readable Markdown link:

```markdown
[ADS · LNA_Stage1 · R1,C2](eda://c/7f3a9c)
```

3. Paste one or more links — even mixing ADS with remote SSH HFSS/AEDT windows — directly into your AI agent chat box:

![Mixing local ADS and remote HFSS as native inline capsules in DeepSeek Harness](assets/readme/v05-dsh-inline-chips.png)

4. Or type **`@`** in DeepSeek Harness / Claude Code (or **`#`** in VS Code Copilot) to pick directly from recent captures via MCP Resources (`eda://c/<id>`):

![Native @ autocomplete picking recent EDA captures](assets/readme/v05-dsh-at-picker.png)

## Client Progressive Enhancement

| Client | Experience |
|---|---|
| **DeepSeek Harness (`0.2.2-rc.5+`)** | Pasted links automatically collapse into native inline chips (`ReferenceChipNode`); `@` lists recent captures right at the top. |
| **Claude Code / VS Code Copilot** | Native `@` / `#` MCP Resource mentions (`eda://c/<id>`, `eda://recent`, `eda://connections`) plus Markdown paste. |
| **Codex / Cursor / Plain MCP** | Clean Markdown links resolved transparently by `eda.context`. |
