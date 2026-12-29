# Master OS coverage map

Use this to see which operating system owns a job, what public evidence exists and what to build next. [`os-map.json`](os-map.json) holds the full record: 13 systems and 107 subdomains.

| # | Operating system | Maturity | Subdomains with runnable public code | First thing to compile |
|---|---|---|---|---|
| 1 | Security OS | 4 code in every subdomain | 12 of 12 | Generate a cross-principal authorization matrix from the route table |
| 2 | Observability & SRE OS | 4 code in every subdomain | 11 of 11 | Compile an objective into burn-rate rules and test them with synthetic series |
| 3 | Compliance, Privacy & Sovereignty OS | 4 code in every subdomain | 8 of 8 | Fail the build on an undeclared personal-data column |
| 4 | Identity, Auth & Secrets OS | 4 code in every subdomain | 7 of 7 | Replay a captured token without its key and expect refusal |
| 5 | Data, Storage & Resilience/DR OS | 4 code in every subdomain | 8 of 8 | Restore the off-site copy on an empty machine and time it |
| 6 | Testing, Verification & Chaos OS | 4 code in every subdomain | 8 of 8 | Require each promise to name a test that fails when it is broken |
| 7 | Machine, Compute & Infra OS | 4 code in every subdomain | 8 of 8 | Contain batch work so the database keeps its latency |
| 8 | Supply-Chain & Release OS | 4 code in every subdomain | 8 of 8 | Refuse mutable action refs, widened tokens and too-new releases |
| 9 | FinOps, Billing & Money OS | 4 code in every subdomain | 7 of 7 | Attack the ledger role directly with five planted money faults |
| 10 | Comms, Inbox & Client OS | 4 code in every subdomain | 7 of 7 | Verify domain mail authentication and unsubscribe headers before sending |
| 11 | Knowledge & Research Compiler Meta-OS | 4 code in every subdomain | 7 of 7 | Recompute maturity from evidence paths and reject a hand-edited score |
| 12 | Business & Trade Product OS | 4 code in every subdomain | 8 of 8 | Compile each trade map into required screens, events and tests |
| 13 | Agent & Eval Factory OS | 4 code in every subdomain | 8 of 8 | Track taint across tools, files, memory and sub-agents |

## Read the scores correctly

Maturity is computed from the evidence paths. Level 1 is mapped, 2 has library sources, 3 has runnable code for some subdomains, 4 for all of them, and 5 also needs a dated drill receipt for each. Nothing is at level 5. Level 4 means every subdomain has some code, not that the system is finished.

A path shows that public code exists for part of a subdomain. It does not prove full coverage or client use. Private work is not counted, so a system can be further along than its score. Paths were checked against the commits in `evidence_revisions`.

## One owner per job

Every subdomain appears once and names one `owner`. Some jobs have two sides. Security OS writes the attack that identity must survive, and Identity OS owns the sign-in code. Those rows sit under the system that sets the requirement and name the system that must meet it.

Under ADR-0031 each system has up to four homes:

1. `great-library` holds the sources and contracts on a shelf.
2. `bedrock` turns them into checks, drills and runtime parts that need no model.
3. `agency-os` makes the safe choice the client default.
4. `agent-os` applies it to the agent factory. A `null` home means the system has no work there.

The library never ships to a client.

## Use and update it

```sh
python3 engines/library/library.py find --shelf os-coverage-map backup restore
python3 -B engines/library/os_map_audit.py --snapshot catalogs/os-coverage-map/evidence-snapshot.json
python3 -m unittest engines/library/tests/test_os_shelves.py engines/library/test_os_map_audit.py
```

To change a score, add or remove an evidence path on a subdomain, update `current_maturity`, and run `os_map_audit.py` (with `--snapshot` offline or `--repos-root` against local checkouts). The auditor recomputes maturity strictly from verified evidence paths, checks shard `wired_in` status across the compiled shards, and fails closed on inflation, drift, or missing paths. Every compilation target is marked `proposed` until its code exists.
