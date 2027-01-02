# God Questions

A God Question is never finished, only answered better. Each better answer moves the summit and shows the next one.

## Three tiers

| Tier | What it is | Where |
|---|---|---|
| Canonical index | 845 unified, schema-validated records across Tiers 0–2 plus absorbed Bedrock Moonshot (`MGQ-*`) and Stratum-06 (`GQ-*`/`GQ-DQ-*`) questions with telemetry (`times_asked`, `problems_waiting`) and pinned provenance | [canonical-index.json](canonical-index.json) |
| Tier 0 | 12 crown questions, one for each field. Permanent | [tier-0-crown-12.json](tier-0-crown-12.json) |
| Tier 1 | 797 frontier questions in 11 bundles. A map to search, never something to load whole | [tier-1/](tier-1) |
| Tier 2 | Live experiments with a baseline and a test that can fail. Bedrock owns them | [tier-2-pointers.json](tier-2-pointers.json) |
| Executable falsifiers | 10 schema-validated offline `exit 0/1/2` Tier-2 probes across Bedrock checks, Agency OS reliability, and compute/token scaling | [executable-falsifiers.json](executable-falsifiers.json) |

Every Tier 1 question gives the number that would move (`infinite_metric`), what perfect looks like (`game_dev_ideal`), what stops us today
(`current_cliff`), how much compute it needs (`compute_regime`) and the cheapest first test (`first_falsifier`).

These are questions and proposed tests. Numbers in them are targets or claims to check, not results.

## How a question moves

1. Query or pull the highest-leverage unanswered question for a domain/pillar:
   - `python3 engines/god-questions/gq.py next --pillar bedrock --json` (or `python3 engines/library/library.py gq next --pillar bedrock`)
   - `python3 engines/god-questions/gq.py query --domain architecture --q "monorepo"`
   - `python3 engines/library/library.py find <words>`
2. Record real demand when an agent or workflow consults or blocks on a question:
   - `python3 engines/god-questions/gq.py record-ask <id> --waiting-delta 1 --set-status testing`
3. Pick one only when you have a lever to pull, a baseline and a test that could prove you wrong.
4. It then becomes a Tier 2 experiment in Bedrock, under the [five rules](https://github.com/siso-os/siso-ecosystem/blob/4af24e676ca9cfcbafe6773b78100c775d5a8f4c/GOD-QUESTIONS/DOCTRINE.md).
5. When the number moves, record evidence (`python3 engines/god-questions/gq.py resolve <id> --status answered --summary ... --evidence ...`), and ask the question again from the new height.

See the [God Questions engine README](../../engines/god-questions/README.md), [canonical schema](../../schemas/god-question-index.schema.json), and [executable falsifiers schema](../../schemas/god-question-falsifiers.schema.json) for validation (`validate --check-sources`), deterministic Tier-2 probes (`probe --all`), and provenance-preserving external store unification (`merge-import`).

## What was held out

The full bank has 1,080 Tier 1 questions. 283 were held out because they touch internal work, people, machines or client delivery. That includes
the whole of bundle B12. IDs were kept, so the gaps are expected.
