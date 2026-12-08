# Book Alignment — *Building AI Agents for Network Operations*

**Source of chapter titles:** the companion repository README (`PacktPublishing/Building-AI-Agents-for-Network-Operations`, section "Book chapter and lab map"), checked 2026-12-06. **These mappings are verified against that README, not against the manuscript.** Before quoting a chapter on camera, confirm against the published book. No page numbers or section numbers are claimed here.

## What the book teaches vs what AVI-v2 adds

The book teaches the patterns on mock devices with Ollama: prompts, structured output, memory, tool calling, MCP, production readiness. AVI-v2 assumes those patterns and asks a different question: **what does it take for the system around the model to be trustworthy enough to operate a network?**

| Book chapter (per companion README) | Pattern taught | Where AVI-v2 continues it |
|---|---|---|
| Ch 1: Understanding AI Agents for Network Operations | Concepts | Ep01 framing: the model is a component, not the application |
| Ch 2: LLM Fundamentals and Local Setup | Ollama, local models | Ep01 `OllamaProvider` behind a provider-independent interface |
| Ch 3: Prompt Engineering for Network Automation | RACE prompts | Ep01 planner prompt; Ep04 shows why context selection matters more than prompt wording |
| Ch 4: Parsing Network Outputs into Structured Data | LLM-parsed CLI → JSON | **Ep01–02 deliberately reverse this:** the device emits JSON, and Pydantic, not the model, validates it. The model never parses device output. |
| Ch 5: Building a Network Chatbot with Memory | Conversation memory | Ep04 context engineering (freshness, budgets, provenance) instead of chat history |
| Ch 6: Designing Tools and Agentic Workflows | Tool definitions | Ep01 tool contracts; Ep05 tool registry and authorization |
| Ch 7: Building the Main Network Troubleshooting Agent | Agentic troubleshooting on a mock spine/leaf | Ep06 bounded investigation with verification. Same spine/leaf shape, real cEOS. |
| Ch 8: From Lab Agents to Reusable Tools with MCP | MCP server/client | Ep07 governed MCP: authn/authz, audit, tool integrity |
| Ch 9: Moving Toward Production-Ready Network Agents | Safe tool boundaries, checklists | Ep05 harness, Ep08 governance, Ep09 controlled execution, Ep10 readiness assessment |
| Appendix A: AI Network Agent Design Toolkit | Worksheets, tool contract template | Ep01's `bgp_summary` contract follows the Appendix A `tool-contract.yaml` shape (device, total_peers, established_peers, neighbors; error shape `allowed` + `reason`) |

## Continuity choices

- **Lab:** the book's optional live lab uses Containerlab + Arista cEOS (`ceos:4.32.0F`) with a management VRF. AVI-v2 uses the same image family and management pattern.
- **Topology:** the book's mock scenario is spine/leaf with `leaf2` in trouble. AVI-v2's lab keeps spine/leaf naming (`spine1`, `spine2`, `leaf1`, `leaf2`).
- **Models:** the book uses `llama3.2:3b` as its baseline. AVI-v2 defaults to the same and makes the model configurable (`AVI_MODEL`).
- **Collector:** the book's live labs use Netmiko. AVI-v2 uses pyATS/Unicon, per the series architecture. The `Collector` protocol keeps a Netmiko backend possible.
