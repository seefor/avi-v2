# Quick Start

Three levels. Each one works without the next. AVI reads `.env` from the repository root, then from the current directory, which wins. (At tag `ep01`, only the current directory is read, so run it from the repository root.)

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

Expected at tag `ep01`: `238 passed, 8 skipped`. The skipped tests need the lab or a model.

```bash
avi tools
avi observe --device leaf1 --tool bgp_summary
avi observe --device leaf9 --tool bgp_summary         # DENIED: not in inventory
avi observe --device leaf1 --tool show_running_config # DENIED: not an approved tool
```

Fixture output is labelled `⚠ recorded fixture data, NOT a live device observation`.

### Several devices (Episode 02)

```bash
avi snapshot --tool bgp_summary --all --as-of 2026-12-06T00:01:00+00:00   # complete, exit 0
AVI_FIXTURES_DIR=fixtures/eos/scenarios/ep02-mixed \
  avi snapshot --tool bgp_summary --all --as-of 2026-12-06T00:10:00+00:00 # partial, exit 8
avi snapshot --tool bgp_summary --devices leaf1,leaf9                     # rejected, nothing collected, exit 2
avi show-snapshot <run-id> --as-of 2026-12-06T00:10:00+00:00              # rebuilt from stored evidence
```

| Exit code | Snapshot meaning |
|---|---|
| 0 | Every authorized device answered with valid, fresh data, and nothing was flagged |
| 2 | Rejected; nothing was collected |
| 4 | No device answered with valid data |
| 5 | The evidence can't be trusted; totals are withheld |
| 6 | Evidence couldn't be written; results were withheld |
| 8 | Needs attention: partial, interrupted, stale, or flagged |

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
- [Containerlab](https://containerlab.dev/install/). On macOS, Containerlab runs **inside a Linux VM** (OrbStack arm64 VM is the verified path); Docker Desktop alone isn't enough. See [LAB_SETUP.md](LAB_SETUP.md).
- The Arista **cEOS-lab** image. It's free, but you need an Arista account to download it, and the image can't be redistributed. Download it from arista.com, then:

```bash
docker import cEOS-lab-<version>.tar.xz ceos:<version>
```

On Apple Silicon, the x86-64 `cEOS64-lab-4.32.0F` image runs under Rosetta in an OrbStack arm64 VM (verified 2026-12-08, about 2.7 GB RAM per node). Run AVI inside that VM too; details in [LAB_SETUP.md](LAB_SETUP.md) path A.

### Deploy

```bash
pip install -e '.[dev,lab]'
cd lab/containerlab
CEOS_IMAGE=ceos:<version> sudo -E containerlab deploy -t avi.clab.yml
cd ../..
```

Four nodes (`spine1`, `spine2`, `leaf1`, `leaf2`) come up on Containerlab's default `clab` network (`172.20.20.0/24`), matching `lab/inventory.yaml`. All 8 BGP sessions take about 75 s. After a redeploy, clear old SSH host keys: `for ip in 172.20.20.{11,12,21,22}; do ssh-keygen -R $ip; done`.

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
