# Episodes

Episode folders contain **documentation only**. All code lives in `avi_core/`, which is one application that grows each episode. To reproduce an episode exactly, check out its tag:

```bash
git checkout ep01
```

| # | Folder | Title | Tag |
|---|---|---|---|
| 01 | [01-foundation](01-foundation/) | Building a Trustworthy AI Network Engineer from Scratch | `ep01` (released 2026-12-08) |
| 02 | [02-network-state](02-network-state/) | Stop Feeding Raw CLI Output to AI Agents | — (not released; live-lab gate open) |
| 03 | 03-intent | Intent vs. Operational State | — |
| 04 | 04-context | Beyond Prompt Engineering: Context Engineering | — |
| 05 | 05-harness | Building an AI Agent Harness | — |
| 06 | 06-investigation | Teaching an AI Agent to Investigate and Verify | — |
| 07 | 07-mcp | Building MCP Servers You Can Actually Trust | — |
| 08 | 08-governance | Before Your AI Agent Touches the Network | — |
| 09 | 09-execution | I Finally Let My AI Agent Change the Network | — |
| 10 | 10-integration | Building an Event-Driven Agentic NetOps Platform | — |

Each episode has three documents:

- `README.md`: the operational problem, principle, NAF alignment, decisions, security boundary, and what AVI still can't do.
- `WALKTHROUGH.md`: the recording script and demo, with success and failure paths.
- `EVALUATION.md`: how the episode's claims are tested, and what's verified vs only tested.

See [docs/SERIES_ROADMAP.md](../docs/SERIES_ROADMAP.md).
