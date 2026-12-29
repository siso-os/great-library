# Observability and SRE OS

Pick a domain, open its contract and turn the success criteria and falsifier into a test or drill. The 11 contracts are proposals at stage `reasoned`: none has a recorded caller yet.

| Domain | Test this | Repositories | Reading |
|---|---|---|---|
| SLOs, error budgets and burn-rate alerting | [contract](shards/observability-sre-os.slo.multiwindow-burn-rate-from-one-objective.shard.json) | 4 | 4 |
| OpenTelemetry signals and context | [contract](shards/observability-sre-os.telemetry.trace-context-and-stable-attribute-contract.shard.json) | 21 | 9 |
| Alert routing, deadman switches and delivery proof | [contract](shards/observability-sre-os.alerting.independent-deadman-with-delivery-receipts.shard.json) | 8 | 4 |
| cgroup, memory pressure and OOM isolation | [contract](shards/observability-sre-os.host-pressure.cgroup-slices-psi-and-protected-control-plane.shard.json) | 6 | 5 |
| Disk, staging and tmpfs capacity | [contract](shards/observability-sre-os.capacity.staging-tmpfs-and-disk-headroom-admission.shard.json) | 3 | 4 |
| Overload, retries and metastable failure | [contract](shards/observability-sre-os.overload.retry-budgets-load-shedding-and-metastability.shard.json) | 2 | 5 |
| Gray failure and success-shaped errors | [contract](shards/observability-sre-os.gray-failure.negative-canaries-for-success-shaped-errors.shard.json) | 3 | 2 |
| Canary analysis and rollback | [contract](shards/observability-sre-os.release-safety.canary-with-automatic-reversible-abort.shard.json) | 1 | 3 |
| Fault injection and restore drills | [contract](shards/observability-sre-os.resilience.steady-state-chaos-and-timed-restore-drills.shard.json) | 6 | 5 |
| Cardinality, cost and scrubbing | [contract](shards/observability-sre-os.telemetry-hygiene.cardinality-budgets-and-bounded-scrubbing.shard.json) | 7 | 3 |
| Incident practice and learning | [contract](shards/observability-sre-os.incident-learning.incident-to-executable-check.shard.json) | 1 | 3 |

Run these at the repository root. `pull` prints a pinned intake recipe and does not download code.

```sh
python3 engines/library/library.py find --shelf observability-sre-os burn rate
python3 engines/library/library.py find --shelf observability-sre-os --tag domain:alerting --limit 20 --json ""
python3 engines/library/library.py pull observability-sre-os/prometheus/alertmanager --json
engines/library/bin/siso-library-query --search "burn rate"
```

## What is here

- [`shards/`](shards/) holds one contract per domain in the same `siso.shard/1` format as [frontier patterns](../frontier-patterns/README.md). [`index.json`](index.json) groups them by owner.
- [`entries.json`](entries.json) holds 45 repositories, each with its licence and commit read on 2026-12-29. A dual licence names the option chosen.
- [`bibliography.json`](bibliography.json) holds 34 standards and papers with the invariants to test.

The burn-rate numbers are the SRE Workbook's starting point for a 99.9% objective. Tune them to your traffic.

## Reference only

Most of these fall outside the [licence allowlist](../../schemas/licence-allowlist.json), and one is no longer maintained. Do not copy their code here or into client work.

| Repository | Licence seen on 2026-12-29 | Why it is not in `entries.json` | Permissive option |
|---|---|---|---|
| `grafana/loki` | AGPL-3.0 | Network copyleft. | `VictoriaMetrics/VictoriaLogs`, `quickwit-oss/quickwit` |
| `grafana/grafana` | AGPL-3.0 | Network copyleft. Never embed it in a client product. | `perses/perses` |
| `grafana/tempo` | AGPL-3.0 | Network copyleft. | `jaegertracing/jaeger` |
| `grafana/mimir` | AGPL-3.0 | Network copyleft. | `thanos-io/thanos`, `cortexproject/cortex` |
| `grafana/pyroscope` | AGPL-3.0 | Network copyleft. | `parca-dev/parca` |
| `grafana/k6` | AGPL-3.0 | Use only as a separate load-test program. | `Shopify/toxiproxy` for network faults |
| `vectordotdev/vector` | MPL-2.0 | Weak copyleft. Reference-only in the licence allowlist. | `fluent/fluent-bit`, the OpenTelemetry collector |
| `openobserve/openobserve` | AGPL-3.0 | Network copyleft. | `ClickHouse/ClickHouse` |
| `netdata/netdata` | GPL-3.0 | Copyleft agent. | `prometheus/node_exporter` |
| `SigNoz/signoz` | Mixed: MIT plus commercial `ee/` | Directory-level split needs review before any copy. | `jaegertracing/jaeger` with ClickHouse |
| `keephq/keep` | Mixed: MIT plus commercial `ee/` | Directory-level split needs review before any copy. | `prometheus/alertmanager` |
| `getsentry/sentry` | FSL-1.1-Apache-2.0 | Source-available until each version converts. | OpenTelemetry SDK error events |
| `facebookincubator/oomd` | GPL-2.0 | Copyleft. Its ideas are available through systemd-oomd as a host service. | Host configuration only |
| `systemd/systemd` | GPL-2.0 at the root, much under LGPL-2.1-or-later | Copyleft host software. Configure it, do not copy it. | Host configuration only |
| `Unleash/unleash` | AGPL-3.0 | Network copyleft. | A small flag table in your own database |
| `google/slo-generator` | Apache-2.0, archived upstream | Permissive but no longer maintained. | `slok/sloth`, `prometheus-community/pyrra` |

## Keep it correct

Run at the repository root after changing a shard. `index.json` is generated, so do not edit it.

```sh
python3 engines/library/admission_gate.py catalogs/observability-sre-os/shards
engines/library/bin/siso-shard-collect distill --shards catalogs/observability-sre-os/shards --out catalogs/observability-sre-os/index.json
python3 -m unittest engines/library/tests/test_os_shelves.py
```
