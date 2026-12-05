# Point-and-Ask & ADS Context Guide

## Recommended: Point-and-Ask Selection Popover (`0.3.0a1`)

1. Select schematic, layout, library-tree, or DDS items inside Keysight ADS and open the selection popover.
2. Type a short instruction and pick one action:
   - **`Enter`**: Copies a single compact handle (`[@eda:S2 ...]`) to your clipboard.
   - **`+ 暂存 / Stage`**: Adds the selection quietly to the persistent queue (mix across tools or SSH hosts).
   - **`Ctrl+Enter`**: Copies the entire staged batch together.
3. Paste the short `[@eda:Sn ...]` handle into **Codex**, **Antigravity**, **Claude Code**, **Cursor**, **Pi**, or **DeepSeek Harness** and hit send.

![ADS Point-and-Ask selection popover floating over real schematic](assets/readme/showcase-ads-popover.png)

---

## Legacy Right-Click Copy Mode (`EDA_CONTEXT:v2:`, Backward Compatible)

Right-click **Copy ADS Context** in the project tree (to share a view) or on the schematic canvas (to share the selected component):

![ADS tree and canvas actions](images/context-actions.png)

Paste the copied `EDA_CONTEXT:v2:` text into your Agent input and add your request. The input illustration below abbreviates JSON for readability; always paste the full copied block rather than the abbreviated example:

![Agent input illustration](images/context-agent-input.png)

[Download the legacy illustrated guide (PDF)](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/ADS-Context-Guide.pdf).

Verified in Linux ADS 2026 Update 2.1: tree copies the schematic view, canvas copies `R1`, and MCP independently checks the exact design and selected component.
