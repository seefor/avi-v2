# Episode 01 Live-Lab Acceptance Checklist

Episode 01 isn't tagged until every **required** item passes on at least one real platform. Record the result, date, and platform for each step. Never mark a step passed from fixture output.

**Record for this run:** platform (A Mac VM / B x86 Linux / C remote host) · host OS + arch · Docker version · `containerlab version` · cEOS image file name + `docker images` tag · Python version · AVI commit SHA.

## 1. Lab prerequisites (required)

- [ ] Linux environment per [LAB_SETUP.md](LAB_SETUP.md) (on a Mac: inside the arm64 VM, not Docker Desktop alone)
- [ ] `docker info` succeeds; `containerlab version` prints (target v0.83.0)
- [ ] Free memory measured before deploy: `free -h` → record ______
- [ ] Management network: the lab uses Containerlab's default `clab` network (`172.20.20.0/24`). If it already exists, the static addresses `.11 .12 .21 .22` must be free on it: `docker network inspect clab --format '{{range .Containers}}{{.IPv4Address}} {{end}}'`. If another non-`clab` network owns `172.20.20.0/24`, deploy fails with "Subnet … already in use"; remove that lab first.
- [ ] `pip install -e '.[dev,lab]'`; `pytest` → all offline tests pass on this host

## 2. Image acquisition (required)

- [ ] Downloaded from arista.com with your own account; file name recorded
- [ ] `docker import <file> ceos:<ver>`; `docker images ceos` shows it
- [ ] Image architecture recorded: `docker image inspect ceos:<ver> --format '{{.Architecture}}'`
- [ ] Image file **not** inside the repo (`git status` clean of `*.tar*`)

## 3. Containerlab deployment (required)

```bash
cd lab/containerlab
CEOS_IMAGE=ceos:<ver> sudo -E containerlab deploy -t avi.clab.yml
sudo containerlab inspect -t avi.clab.yml
```

- [ ] 4 nodes `running` with mgmt IPs `.11 .12 .21 .22` (matching `lab/inventory.yaml`)
- [ ] Rendered config is ours: `docker exec clab-avi-leaf1 Cli -p 15 -c "show running-config section role"` shows `role avi-readonly`
- [ ] Time to all nodes healthy recorded: ______ min. Memory after deploy recorded: ______

## 4. Device connectivity (required)

- [ ] From where AVI runs: `ping -c2 172.20.20.21` (repeat for all 4)
- [ ] `ssh admin@172.20.20.21` works (admin/admin, lab only)
- [ ] `ssh avi-ro@172.20.20.21` works (avi-ro/avi-ro-lab, lab only)

## 5. BGP adjacency validation (required)

As `admin` on each node: `show ip bgp summary`

- [ ] spine1, spine2: 2 peers each, all `Estab`
- [ ] leaf1, leaf2: 2 peers each, all `Estab`
- [ ] Time to converge recorded (Rosetta can be slow): ______

## 6. Read-only account validation (required)

As `avi-ro`:

- [ ] `show ip bgp summary | json` → returns JSON
- [ ] `show version | json` → returns JSON
- [ ] `terminal length 0` → accepted

## 7. Device-side authorization testing (required, **independent of AVI**)

Run these by hand over SSH as `avi-ro`, with no AVI code involved. They prove the device enforces read-only even if every AVI control were bypassed.

| Command as `avi-ro` | Expected | Actual error text (record verbatim) |
|---|---|---|
| `configure` | denied | |
| `configure terminal` | denied | |
| `show running-config` | denied | |
| `bash` | denied | |
| `copy running-config startup-config` | denied | |
| `clear ip bgp *` | denied | |
| `show version detail` | denied (permit rules end in `$`) | |
| `show ip bgp summary vrf all` | denied | |

Not enforceable on the device: EOS authorizes a command **without** its `| json` modifier, so plain `show ip bgp summary` is permitted (still read-only). AVI always sends the JSON form.

- [ ] All rows denied. If `configure` is **accepted**, stop: the role syntax (`config-all`, or rule order) is wrong for this EOS version. Fix the config, redeploy, and repeat. Don't proceed to step 8.
- [ ] Record the exact denial text; `tests/lab/test_live_collect.py::test_live_read_only_account_cannot_configure` asserts on it (Unicon returns the denial as output; it doesn't raise).
- [ ] Confirm the Unicon `eos` plugin connects with this role. If connect fails because Unicon sends a command the role denies, record that command, decide whether it's safe to allow, and update the role and `tests/unit/test_lab_configs.py` together.

## 8. pyATS collection (required)

`.env`: `AVI_COLLECTOR_BACKEND=pyats`, `AVI_DEVICE_USERNAME=avi-ro`, `AVI_DEVICE_PASSWORD=avi-ro-lab`

```bash
avi observe --device leaf1 --tool bgp_summary
avi observe --device spine1 --tool device_facts
AVI_LAB=1 pytest -m lab -v
```

- [ ] `source: pyats-unicon`, no fixture warning, `2/2 established`
- [ ] `AVI_LAB=1 pytest -m lab` passes (BGP all 4 nodes, facts, read-only account, unreachable host)

## 9. Actual EOS response capture (required)

```bash
python lab/scripts/capture_fixtures.py
git diff --stat fixtures/eos/captured/
```

- [ ] 8 files in `fixtures/eos/captured/<device>/` with `_provenance: captured`, `_sanitized: true`
- [ ] Manually reviewed each file: no serials, MACs, passwords, or config
- [ ] Parsers validated against captures: `pytest` (add a test that normalizes every captured file)
- [ ] **Parser differences found** (synthetic vs real shape) recorded below, and parser fixed if needed. Synthetic fixtures are **kept**, not replaced.

Parser differences found:

| Field / shape | Synthetic assumed | Real cEOS | Fix |
|---|---|---|---|
| | | | |

## 10. Evidence recording (required)

```bash
avi --json observe --device leaf2 --tool bgp_summary   # note run_id
avi show-run <run_id>
```

- [ ] Run header, `policy_decision`, `outcome`, and one `ok` observation with `collected_at` and raw JSON
- [ ] `avi ask "Shut down Ethernet1 on leaf1"` → `refused_state_change`; `show-run` shows `request_screen` + `outcome`, no observation
- [ ] `avi observe --device leaf9 --tool bgp_summary` → `rejected`, recorded

## 11. Failure handling (required)

- [ ] Stop a node: `docker stop clab-avi-leaf2`; `avi observe --device leaf2 --tool bgp_summary` → `collection_error` (`timeout` or `unreachable`) within the configured timeout, recorded as an error observation. Then `docker start clab-avi-leaf2`.
- [ ] Wrong password (`AVI_DEVICE_PASSWORD=wrong`) → `collection_error`, kind `auth` (record the actual kind if it differs)
- [ ] Unreachable address: `AVI_LAB=1 pytest -m lab -k unknown_host` passes

## 12. Credential redaction (required)

- [ ] `sqlite3 .avi/evidence.db .dump | grep -c avi-ro-lab` → `0` (after all the steps above, including the wrong-password run)
- [ ] `avi ask "BGP on leaf1, password is avi-ro-lab"` → stored request shows `***`
- [ ] Unicon session logs are in `AVI_SESSION_LOG_DIR` (default `.avi/session-logs/`), not `/tmp`: directory `0700`, files `0600` (`stat -c '%a %n' .avi/session-logs .avi/session-logs/*`), and `grep -l avi-ro-lab .avi/session-logs/*` finds nothing. No new `/tmp/*-cli-*.log` files appear.

## 13. Lab teardown and reproducibility (required)

```bash
cd lab/containerlab && sudo containerlab destroy -t avi.clab.yml --cleanup
```

- [ ] `docker ps` shows no `clab-avi-*` containers
- [ ] Clear the old SSH host keys (every deploy generates new ones; Unicon uses the system `ssh` and `known_hosts`, and refuses a changed key):
  `for ip in 172.20.20.{11,12,21,22}; do ssh-keygen -R $ip; done`
- [ ] Redeploy from scratch, then repeat steps 5, 8 and 10 → same results
- [ ] Tested versions written into `lab/containerlab/avi.clab.yml` header and [LAB_SETUP.md](LAB_SETUP.md)

## Run record: 2026-12-08 (platform A, Apple Silicon)

**Environment.** MacBook Pro M2 Pro, 32 GB, macOS 27.2.1 · OrbStack 2.2.5, machine `containerlab`: Debian 13 (trixie) arm64, kernel 7.2.12-orbstack, 16 GB, Rosetta enabled · Docker 28.5.2 · Containerlab **0.75.0** (not the 0.83.0 target; it was already installed and passed) · `cEOS64-lab-4.32.0F.tar.xz` imported as `ceos:4.32.0F` (Docker labels it `arm64` because `docker import` stamps the host arch; the EOS binaries are `x86_64` and run under Rosetta) · Python 3.13.5 (Debian) in a venv inside the VM, pyats 26.11, unicon 26.11 · AVI runs **inside the VM** (macOS can't route to the lab's Docker network); Ollama 0.40.16 on the Mac via `http://host.orb.internal:11434`.

| Step | Result | Notes |
|---|---|---|
| 1 Prerequisites | **Pass** | Free memory before deploy: 14.5 GB. Offline suite in the VM: 226 passed / 8 skipped (before this round's fixes). |
| 2 Image | **Pass** | Downloaded by the owner from arista.com; not in the repo. |
| 3 Deploy | **Pass, after fix** | First deploy failed: `Subnet 172.20.20.0/24 already in use by Docker network "clab"`. Fixed by using the default `clab` network. Deploy 54 s; memory after deploy ≈ 2.7 GB **per node** (≈ 10.7 GB for 4), about double the earlier estimate. |
| 4 Connectivity | **Pass** | ping and SSH (admin, avi-ro) to all 4. |
| 5 BGP | **Pass** | 8/8 sessions `Estab`; 70–78 s from deploy start, measured on three deploys. |
| 6 Read-only account | **Pass, after fix** | With the original role every permitted command was **denied** too: EOS authorizes `show version` without `| json`, so a rule ending `\| json` never matches. Fixed (see step 7). |
| 7 Device-side authorization | **Pass** | All denied, verbatim below. Rules turned out to be **prefix** matches (`show version detail` was permitted); every permit now ends in `$`. Verified from a clean startup-config on spine2. |
| 8 pyATS | **Pass, after test fix** | `source: pyats-unicon`, 2/2 established. Lab suite 7/7. The read-only test expected `SubCommandFailure`; Unicon actually raises `StateMachineError` on `configure()` and returns `execute()` denials as output. Test now asserts the device's denial text. |
| 9 Capture | **Pass** | 8 files, `_sanitized: true`, reviewed by hand. **No shape differences** from the synthetic fixtures (same keys and types). Value difference only: real leaves receive 2 prefixes per peer; the synthetic fixtures say 3. Synthetic fixtures kept unchanged. |
| 10 Evidence | **Pass** | Every run has exactly one `outcome`. observe → `policy_decision, outcome` + 1 `ok` observation. Shut → `request_screen, outcome`, no observation. leaf9 → `rejected`, no observation. |
| 11 Failures | **Pass** | Stopped leaf2 → `collection_error` kind `unreachable` in 15 s (= timeout), `error` observation. Wrong password → kind `auth` (`CredentialsExhaustedError`). Unknown host test passed. |
| 12 Redaction | **Pass, with a finding** | DB dump: 0 occurrences of the real or the wrong password. Pasted password stored as `***`. Unicon writes one session log per connection to `/tmp/<device>-cli-<timestamp>.log`, **mode 0666**: no password in any of them, but device output is world-readable on a shared host (documented limitation). |
| 13 Teardown / redeploy | **Pass, after procedure fix** | `destroy --cleanup` leaves no `clab-avi-*` containers and keeps the shared `clab` network. After redeploy, 6/7 lab tests failed: new SSH host keys vs. `known_hosts` (`Host key verification failed`; failed closed). Clearing the 4 keys (added above) → 7/7, observe OK. |

**Step 7 denial text (cEOS-lab 4.32.0F, as `avi-ro`):**

| Command | Actual |
|---|---|
| `configure` | `% Authorization denied for command 'configure' at line 1` |
| `configure terminal` | `% Authorization denied for command 'configure terminal' at line 1` |
| `show running-config` (also `\| json`) | `% Authorization denied for command 'show running-config' at line 1` |
| `show startup-config` | `% Authorization denied for command 'show startup-config' at line 1` |
| `bash` | `% Authorization denied for command 'bash' at line 1` |
| `copy running-config startup-config` | `% Authorization denied for command 'copy running-config startup-config' at line 1` |
| `write memory` | `% Authorization denied for command 'write memory' at line 1` |
| `clear ip bgp *` | `% Authorization denied for command 'clear ip bgp *' at line 1` |
| `enable` | `% Authorization denied for command 'enable' at line 1` |
| `reload` | `% Unavailable command (not supported on this hardware platform) at line 1` (cEOS has no reload; not an authorization result) |
| `show version detail`, `show ip bgp summary vrf all` | `% Authorization denied …` (after the `$` fix) |
| Unicon `configure()` | `StateMachineError: Failed while bringing device to "config" state`; session stays in `enable` |

**Parser differences found:**

| Field / shape | Synthetic assumed | Real cEOS | Fix |
|---|---|---|---|
| All `show ip bgp summary` / `show version` keys and types | — | identical | none needed |
| `prefixReceived` per leaf peer | 3 | 2 | none (value, not shape); synthetic kept |
| Authorization denial | not modelled | returned as plain output, no exception | `decode_json` reports it as `auth` instead of `parse` |

**Follow-up, same day (release review items):**

- **Session logs:** collector now writes Unicon logs to a private directory (0700, files 0600). Re-tested live: lab suite 7/7; observe, wrong password, and stopped node behave as before; 10/10 log files `0600`, directory `0700`, 0 new `/tmp` logs, 0 password occurrences in logs or evidence DB; user `nobody` denied.
- **Host keys:** `ssh-keygen -R` on the four lab addresses removes only those entries (unrelated entries, including `172.20.20.99`, survive; backup in `known_hosts.old`). Host-key checking stays on.

## Sign-off

| | |
|---|---|
| Platform(s) passed | A (Apple Silicon, OrbStack arm64 VM, x86-64 cEOS under Rosetta) |
| Containerlab / cEOS versions | Containerlab 0.75.0 / cEOS-lab 4.32.0F (`cEOS64`) |
| Date | 2026-12-08 |
| Open issues | Not run on x86-64 Linux (B) or a remote host (C). Containerlab 0.83.0 not tested. (The world-readable `/tmp` session logs found in step 12 were fixed the same day; see the follow-up below.) |

When every required item passes: update `episodes/01-foundation/EVALUATION.md` (Blocked → Verified, with dates), commit the captured fixtures, and request architectural review before tagging `ep01`.
