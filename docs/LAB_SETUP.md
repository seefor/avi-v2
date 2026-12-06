# Lab Setup and Portability

The network OS is **Arista cEOS-lab** (architectural decision; don't change it without review). This page lists what's required to run the 4-node lab on each supported platform, and what's verified.

## Verification status (2026-12-06)

| Item | Status |
|---|---|
| Lab deployed on any platform | **Not yet.** No live run has happened. |
| Tested Containerlab version | **None.** Target: v0.83.0 (latest stable per GitHub releases, 2026-11-06/07) |
| Tested cEOS version | **None.** Target: cEOS-lab 4.32.0F (`cEOS64-lab-4.32.0F.tar.xz`) |
| Official ARM64 cEOS-lab image | **Unverified.** No arista.com page found that confirms one (see below) |
| Python + pyATS/Unicon | Verified on macOS arm64, Python 3.11 / 3.12 / 3.13 / 3.14 (pyats 26.10, unicon 26.10) |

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

## Resource planning (estimate, not measured)

No official per-node figure exists. Plan for roughly 1–1.5 GB RAM per cEOS node (4 nodes ≈ 4–6 GB) plus Docker overhead, plus Ollama (`llama3.2:3b` ≈ 2 GB on disk; `qwen2.5:14b` ≈ 9 GB). **This is an estimate; measure it at the lab gate and record the real numbers here.**

## Licensing summary

- **cEOS-lab:** free download with an Arista account; terms not confirmed; don't redistribute images, and don't commit them.
- **Containerlab:** open source (BSD-3-Clause).
- **pyATS:** Cisco's pyATS license (free to use); installed from PyPI.
- **Ollama models:** each model has its own license; check before publishing outputs commercially.
