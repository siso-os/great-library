# God Questions

A God Question is never finished, only answered better. Each better answer moves the summit and shows the next one.

## Three tiers

| Tier | What it is | Where |
|---|---|---|
| Tier 0 | 12 crown questions, one for each field. Permanent | [tier-0-crown-12.json](tier-0-crown-12.json) |
| Tier 1 | 797 frontier questions in 11 bundles. A map to search, never something to load whole | [tier-1/](tier-1) |
| Tier 2 | Live experiments with a baseline and a test that can fail. Bedrock owns them | [tier-2-pointers.json](tier-2-pointers.json) |

Every Tier 1 question gives the number that would move (`infinite_metric`), what perfect looks like (`game_dev_ideal`), what stops us today
(`current_cliff`), how much compute it needs (`compute_regime`) and the cheapest first test (`first_falsifier`).

These are questions and proposed tests. Numbers in them are targets or claims to check, not results.

## How a question moves

1. Search Tier 1 when you plan or research: `python3 engines/library/library.py find <words>`.
2. Pick one only when you have a lever to pull, a baseline and a test that could prove you wrong.
3. It then becomes a Tier 2 experiment in Bedrock, under the [five rules](https://github.com/siso-os/siso-ecosystem/blob/8bf10cf1af435f4c24961f51915974cfe87bbfc2/GOD-QUESTIONS/DOCTRINE.md).
4. When the number moves, record it, and ask the question again from the new height.

## What was held out

The full bank has 1,080 Tier 1 questions. 283 were held out because they touch internal work, people, machines or client delivery. That includes
the whole of bundle B12. IDs were kept, so the gaps are expected.
