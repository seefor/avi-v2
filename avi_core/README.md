# avi_core

The single AVI application. Modules appear in the episode that needs them. See [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) for the full map, including planned modules that intentionally don't exist yet.

```text
avi_core/
├── config.py              typed settings (env / .env)
├── inventory.py           static lab inventory (replaced by Infrahub in Ep03)
├── contracts/             Pydantic contracts: tools, BGP, facts, observations
├── security/              ReadOnlyPolicy: the only path to an AuthorizedToolCall
├── evidence/              append-only SQLite evidence + audit records
├── collector/             NAF Collector: fixture backend, eos normalizers, pyats/
├── orchestration/         NAF Orchestration: models/, planner, workflow
└── presentation/          NAF Presentation: the avi CLI
```

Rule of thumb: if a module needs `pyats`, `unicon`, `nornir`, or `netmiko`, it belongs in `collector/` (read) or, from Ep09, `executor/` (write). Nowhere else.
