# Lab Setup and Portability

The network OS is **Arista cEOS-lab** (architectural decision; don't change it without review). This page lists what's required to run the 4-node lab on each supported platform, and what's verified.

## Verification status (updated 2026-12-08)

| Item | Status |
|---|---|
| Lab deployed | **Verified 2026-12-08** on path A (Apple Silicon M2 Pro, OrbStack 2.2.5 arm64 Debian 13 VM). Paths B and C: not run. |
| Tested Containerlab version | **0.75.0** (passed). 0.83.0 is the latest release but hasn't been tested. |
| Tested cEOS version | **cEOS-lab 4.32.0F** (`cEOS64-lab-4.32.0F.tar.xz`, x86-64 under Rosetta) |
| Official ARM64 cEOS-lab image | **Unverified.** No arista.com page found that confirms one (see below) |
| Python + pyATS/Unicon | Offline: macOS arm64, Python 3.11–3.14 (pyats/unicon 26.10). Live: Debian 13 arm64 VM, Python 3.13.5, pyats/unicon 26.11 |

Update this table and the header of `lab/containerlab/avi.clab.yml` with the exact versions that pass [LIVE_LAB_ACCEPTANCE.md](LIVE_LAB_ACCEPTANCE.md).

## What the sources say

| Question | Answer | Source |
|---|---|---|
| Does Docker Desktop alone run Containerlab on a Mac? | **No.** "Darwin (macOS kernel) is not Linux… some of the Linux-specific features that containerlab relies on are simply not present on macOS." Containerlab runs **inside** a Linux VM. | https://containerlab.dev/macos/ |
| Recommended Mac path | OrbStack → create an **arm64** Linux VM → install Containerlab in the VM. Alternative: the Containerlab devcontainer (≥ v0.60.0 on ARM64 macOS). | https://containerlab.dev/macos/ |
| cEOS on ARM64 | The Containerlab page says only that Arista "announced the imminent cEOS availability sometime in 2024". It lists **"Arista cEOS x64"** as an image known to work **under Rosetta** in the arm64 VM, with a warning that Rosetta has a performance penalty. | https://containerlab.dev/macos/ |
| Official Arista ARM64 cEOS-lab | **Not confirmed.** Arista's 64-bit images readme (2026-10-05) mentions EOSarm only for hardware switches and says customers "should use the 64-bit cEOS-lab & vEOS-lab with sufficient memory allocated". Third-party posts mention `cEOSarm-lab-*` from ~4.33; that isn't authoritative. | arista.com 64Bit-Images-Readme.pdf |
| Image access | "Arista requires its users to register with arista.com before downloading any images." Redistribution terms couldn't be read; **assume no redistribution**: every user downloads their own image. | https://containerlab.dev/manual/kinds/ceos/ |
| Import command | `docker import cEOS64-lab-4.32.0F.tar.xz ceos:4.32.0F` | https://containerlab.dev/manual/kinds/ceos/ |
| cgroups | Before 4.32.0F cEOS needs cgroups v1; from 4.32.0F v1 or v2 is detected automatically. This is why 4.32.0F is the floor. | https://containerlab.dev/manual/kinds/ceos/ |
| Startup-config handling | A user-provided startup-config **replaces** Containerlab's template; nothing is merged. Our configs therefore render the management VRF, `Ma0` address and default route themselves from Containerlab's template variables. | containerlab `nodes/ceos` source + kind page |
| Per-node resources | **No official figure.** | — |

## Setup paths

### A. Apple Silicon Mac (arm64 Linux VM)

1. Install OrbStack and create an **arm64** Ubuntu VM (or use the Containerlab devcontainer).
2. Inside the VM: `bash -c "$(curl -sL https://get.containerlab.dev)"`, then check `containerlab version`.
3. Download cEOS-lab from arista.com (account required) and `docker import` it **inside the VM**.
   - If a verified ARM64 cEOS-lab image exists for your account, prefer it.
   - Otherwise use the x86-64 `cEOS64-lab` image under Rosetta. Containerlab documents this as working, with a performance penalty. With 4 nodes, watch for BGP sessions that take a long time to establish.
4. Clone this repo inside the VM (or share the folder) and follow path B from step 3.

What the 2026-12-08 run needed on top of this (path A):

- **Run AVI inside the VM.** macOS can't reach the lab's Docker network (`172.20.20.0/24` lives inside the VM). Debian needs `sudo apt-get install python3-venv python3-dev build-essential`; then create a venv **outside** the repo (for example `~/avi-venv`) and `pip install -e '.[dev,lab]'` from the shared `/Users/...` path.
- **Model from the VM:** `AVI_OLLAMA_URL=http://host.orb.internal:11434` reaches Ollama on the Mac.
- **`docker import` labels the x86-64 image `arm64`.** That's the host arch stamp, not the binaries (`show version | json` reports `architecture: x86_64`). Rosetta must be enabled in OrbStack (`orbctl config show | grep rosetta`).
- **After every redeploy, clear the old SSH host keys** (see LIVE_LAB_ACCEPTANCE.md step 13).

Known caveat (Containerlab docs): MD5-authenticated BGP can stay in `Active` on OrbStack VMs. This lab doesn't use MD5.

**Not sufficient:** Docker Desktop on macOS without a Linux VM running Containerlab.

### B. x86-64 Linux

1. Docker Engine, then `bash -c "$(curl -sL https://get.containerlab.dev)"` (may need `sudo`).
2. `docker import cEOS64-lab-4.32.0F.tar.xz ceos:4.32.0F`
3. `cd lab/containerlab && sudo containerlab deploy -t avi.clab.yml`
4. Continue with [LIVE_LAB_ACCEPTANCE.md](LIVE_LAB_ACCEPTANCE.md).

### C. Remote Linux lab host

Same as B on the remote host. Then either:

- run AVI on the host itself (simplest), or
- run AVI on your laptop and reach `172.20.20.0/24` through an SSH tunnel or a route via the host. AVI's inventory uses those addresses directly.

Make sure `172.20.20.0/24` doesn't collide with the host's existing networks. This is also the fallback when Rosetta performance on a Mac is too poor.

### D. Offline fixture mode (no lab)

```bash
cp .env.example .env    # AVI_COLLECTOR_BACKEND=fixture
pytest
avi observe --device leaf1 --tool bgp_summary
```

Every result is labelled `fixture:synthetic` and "NOT a live device observation". Use it for development, CI, and recording the non-network parts of an episode. Never present it as live.

## Resource planning

No official per-node figure exists. **Measured 2026-12-08 (x86-64 cEOS 4.32.0F under Rosetta, OrbStack):** ≈ 2.7 GB RAM per node, ≈ 10.7 GB for the 4 nodes (VM memory used went from 1.0 to 12.6 GB); ~120–150 % CPU per node while converging; deploy 54 s, all 8 BGP sessions up 70–78 s after deploy start. Native x86-64 Linux will probably need less; not measured. Add Ollama on top (`llama3.2:3b` ≈ 2 GB on disk; `qwen2.5:14b` ≈ 9 GB). On a 32 GB Mac, tear the lab down before running the larger model.

## Licensing summary

- **cEOS-lab:** free download with an Arista account; terms not confirmed; don't redistribute images, and don't commit them.
- **Containerlab:** open source (BSD-3-Clause).
- **pyATS:** Cisco's pyATS license (free to use); installed from PyPI.
- **Ollama models:** each model has its own license; check before publishing outputs commercially.
