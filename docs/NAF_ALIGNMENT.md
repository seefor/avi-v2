# NAF Alignment

Reference: [NAF Framework](https://reference.networkautomation.forum/Framework/Framework/), read 2026-12-06. Quotes below come from that page. Where the framework is silent, this document says so and marks AVI's choice as an interpretation.

NAF describes six "functional building blocks" and calls itself "a high-level reference model". It doesn't mention AI, LLMs, or agents. The closest text is that Orchestration "MAY include logic to correlate multiple events, infer relationships, and determine the appropriate course of action". AVI's reasoning component lives inside Orchestration and inherits its constraints.

## Block mapping

| NAF block | NAF definition (abridged) | AVI implementation | First episode | Status |
|---|---|---|---|---|
| **Intent** | "the persistence layer to store the desired state of the network" | OpsMill Infrahub, behind an adapter with a fixture backend. Ep01 uses a static `lab/inventory.yaml` as a stand-in for inventory only. | Ep03 | Planned |
| **Collector** | "retrieving (i.e., reading) the actual state of the network" | pyATS/Unicon + EOS JSON + Pydantic normalizers; fixture backend for tests | Ep01 | **Implemented (Ep01)** |
| **Observability** | "persists the actual network state, and defines the logic to process it"; SHOULD "generate events when discrepancies are detected" | SQLite. Ep01: basic append-only evidence. Ep02: multi-device snapshots with freshness and last-known results. Ep03: drift detection. Ep10: events. | Ep01 (basic) | Partially implemented |
| **Orchestration** | "coordinated and executed in response to events"; "doesn't directly interact with the network infrastructure" | AVI harness: planner, model providers, workflow; later context, loops, verification, governance | Ep01 | **Implemented (Ep01 slice)** |
| **Executor** | "tasks applied to the network to drive changes … as guided by the intended state" | Nornir behind a controlled interface; a simulated backend first | Ep09 | Planned |
| **Presentation** | "interfaces through which users interact with the system" | CLI (`avi`) | Ep01 | **Implemented (Ep01)** |

## How AVI interprets the interactions

| Interaction | NAF text | AVI choice |
|---|---|---|
| Orchestration ↔ devices | Orchestration "doesn't directly interact with the network infrastructure" | Orchestration only calls the `Collector` and (Ep09+) `Executor` protocols. Enforced by module imports; checked in review. |
| Collector → Observability | Not stated | **Interpretation:** the Collector returns validated observations; Orchestration records them in Observability. The Collector doesn't write to the store, so it stays testable without a database. |
| Drift detection | Observability SHOULD generate events on "discrepancies … between the actual state … and the intended state" | The comparator lives in `observability/` (Ep03), not in Orchestration. |
| Executor input | "SHOULD come from the intended state or be derived from it through data originating from the Observability component" | The Ep09 change content is derived from Infrahub intent by code. The model may choose which drift to address; it never authors device commands. |
| Presentation | "designed to interface with any of the other building blocks as required" | The CLI calls Orchestration. Authorization is enforced in `security/`, **not** in the CLI, so a future API or Slack front end can't skip it. |
| Deployment | "all the blocks MAY be implemented by one or more components as needed" | One package with module boundaries. No microservices. |

## Where AVI goes beyond NAF

NAF is silent on these. They are AVI's own requirements:

- A model is an untrusted proposer; authorization is code (`security/`).
- Evidence identifiers and payload hashes on every observation.
- Human approval bound to the exact change plan (Ep08).
- A separation between operational observations and agent audit records.

## Where AVI is weaker than NAF today

- NAF lists Collector interfaces such as SNMP, Syslog and flow telemetry. AVI collects via SSH CLI JSON only. gNMI is a candidate later; no episode requires it yet.
- NAF expects Observability to emit events. AVI has none until Ep10.
