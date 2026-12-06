# Quick Start

Three levels. Each one works without the next.

| Level | Needs | You get |
|---|---|---|
| 1. Offline | Python ≥3.11 | Tests, the CLI on recorded fixture data |
| 2. + Model | Ollama | `avi ask` with a real local model |
| 3. + Lab | Docker, Containerlab, Arista cEOS image | Live read-only collection |

**Platform note:** pyATS supports Linux and macOS. On Windows, use WSL2.

## 1. Offline

```bash
git clone https://github.com/seefor/avi-v2.git
cd avi-v2
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env           # AVI_COLLECTOR_BACKEND=fixture
pytest
```

Expected: `226 passed, 8 skipped`. The skipped tests need the lab or a model.

```bash
avi tools
avi observe --device leaf1 --tool bgp_summary
avi observe --device leaf9 --tool bgp_summary         # DENIED: not in inventory
avi observe --device leaf1 --tool show_running_config # DENIED: not an approved tool
```

Fixture output is labelled `⚠ recorded fixture data, NOT a live device observation`.

## 2. Add a model

```bash
ollama pull llama3.2:3b
avi ask "What's the BGP state on leaf1?"
avi ask "Show BGP on core-router-9"
avi show-run <run-id-from-above>       # full evidence and audit trail
```

Use another model with `AVI_MODEL=qwen2.5:14b`. Run the model evaluation:

```bash
AVI_MODEL_EVAL=1 pytest -m model -s
```

## 3. Add the live lab

### Prerequisites

- Docker
- [Containerlab](https://containerlab.dev/install/). On macOS, Containerlab runs inside a Linux VM (for example OrbStack or Docker Desktop); follow the Containerlab macOS instructions.
- The Arista **cEOS-lab** image. It's free, but you need an Arista account to download it, and the image can't be redistributed. Download it from arista.com, then:

```bash
docker import cEOS-lab-<version>.tar.xz ceos:<version>
```

On Apple Silicon you need an arm64 cEOS image. **This hasn't been verified for this repo yet**; see [MIGRATION_PLAN.md](MIGRATION_PLAN.md).

### Deploy

```bash
pip install -e '.[dev,lab]'
cd lab/containerlab
CEOS_IMAGE=ceos:<version> sudo -E containerlab deploy -t avi.clab.yml
cd ../..
```

Four nodes (`spine1`, `spine2`, `leaf1`, `leaf2`) come up on `172.20.20.0/24`, matching `lab/inventory.yaml`.

### Point AVI at the lab

In `.env`:

```bash
AVI_COLLECTOR_BACKEND=pyats
AVI_DEVICE_USERNAME=avi-ro       # custom read-only EOS role avi-readonly
AVI_DEVICE_PASSWORD=avi-ro-lab   # lab-only
```

```bash
avi observe --device leaf1 --tool bgp_summary
avi ask "Are spine2's BGP sessions up?"
AVI_LAB=1 pytest -m lab
```

### Tear down

```bash
cd lab/containerlab && sudo containerlab destroy -t avi.clab.yml --cleanup
```

## Troubleshooting

| Symptom | Cause |
|---|---|
| `configuration error: AVI_DEVICE_USERNAME ...` | The pyATS backend needs credentials in `.env`, or set `AVI_COLLECTOR_BACKEND=fixture` |
| `pyATS isn't installed` | `pip install -e '.[lab]'` |
| `status: model_unavailable` | Ollama isn't running, or `AVI_MODEL` isn't pulled |
| `collection_error ... timeout` | Lab not up, or the management network isn't reachable from your host |
| `collection_error ... parse` | The device returned non-JSON output, for example a permission error. Check the `avi-ro` role. |
