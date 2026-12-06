# Episode 01 Live-Lab Acceptance Checklist

Episode 01 isn't tagged until every **required** item passes on at least one real platform. Record the result, date, and platform for each step. Never mark a step passed from fixture output.

**Record for this run:** platform (A Mac VM / B x86 Linux / C remote host) · host OS + arch · Docker version · `containerlab version` · cEOS image file name + `docker images` tag · Python version · AVI commit SHA.

## 1. Lab prerequisites (required)

- [ ] Linux environment per [LAB_SETUP.md](LAB_SETUP.md) (on a Mac: inside the arm64 VM, not Docker Desktop alone)
- [ ] `docker info` succeeds; `containerlab version` prints (target v0.83.0)
- [ ] Free memory measured before deploy: `free -h` → record ______
- [ ] `172.20.20.0/24` unused on the host: `ip route | grep 172.20.20` returns nothing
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
| `show ip bgp summary` (no `\| json`) | denied (only the JSON form is allowed) | |

- [ ] All rows denied. If `configure` is **accepted**, stop: the role syntax (`config-all`, or rule order) is wrong for this EOS version. Fix the config, redeploy, and repeat. Don't proceed to step 8.
- [ ] Record the exact denial text; then update `tests/lab/test_live_collect.py::test_live_read_only_account_cannot_configure` to assert on it.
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
- [ ] Unicon session logs: find where they're written (if anywhere) and confirm the password doesn't appear: `grep -r avi-ro-lab /tmp 2>/dev/null` → record result

## 13. Lab teardown and reproducibility (required)

```bash
cd lab/containerlab && sudo containerlab destroy -t avi.clab.yml --cleanup
```

- [ ] `docker ps` shows no `clab-avi-*` containers
- [ ] Redeploy from scratch, then repeat steps 5, 8 and 10 → same results
- [ ] Tested versions written into `lab/containerlab/avi.clab.yml` header and [LAB_SETUP.md](LAB_SETUP.md)

## Sign-off

| | |
|---|---|
| Platform(s) passed | |
| Containerlab / cEOS versions | |
| Date | |
| Open issues | |

When every required item passes: update `episodes/01-foundation/EVALUATION.md` (Blocked → Verified, with dates), commit the captured fixtures, and request architectural review before tagging `ep01`.
