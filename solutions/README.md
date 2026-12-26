# MyAutoWAF Reference Solutions

This branch contains reference implementations, walkthrough notes, and an automated verification suite for the [MyAutoWAF learning project](../README.md).

## Stage-by-stage walkthroughs

| Stage | Walkthrough | Reference code | Lab files |
| --- | --- | --- | --- |
| 1. Events & ingestion | [01-events.md](docs/01-events.md) | [`myautowaf/importer.py`](../myautowaf/importer.py) | [`compose.yaml`](lab/compose.yaml), [`tutorial.sql`](lab/tutorial.sql) |
| 2. Baselines | [02-baselines.md](docs/02-baselines.md) | [`myautowaf/baselines.py`](../myautowaf/baselines.py) | — |
| 3. Detection & grouping | [03-detection.md](docs/03-detection.md) | [`myautowaf/detector.py`](../myautowaf/detector.py) | [`demo.py`](lab/demo.py), [`test_demo.py`](lab/test_demo.py) |
| 4. Rule replay | [04-replay.md](docs/04-replay.md) | [`myautowaf/replay.py`](../myautowaf/replay.py) | [`replay.sql`](lab/replay.sql) |
| 5. Incident review | [05-review.md](docs/05-review.md) | [`myautowaf/review.py`](../myautowaf/review.py) | — |
| 6. Ranking & splits | [06-ranking.md](docs/06-ranking.md) | [`myautowaf/ranking.py`](../myautowaf/ranking.py) | — |
| 7. AI explanations | [07-explanations.md](docs/07-explanations.md) | [`myautowaf/explanations.py`](../myautowaf/explanations.py) | — |
| 8. Offline simulation | [08-simulation.md](docs/08-simulation.md) | [`myautowaf/simulator.py`](../myautowaf/simulator.py), [`myautowaf/policy.py`](../myautowaf/policy.py) | — |
| 10. Incident links | — | [`myautowaf/links.py`](../myautowaf/links.py) | — |
| 11. Tiered investigation | — | [`myautowaf/investigation.py`](../myautowaf/investigation.py) | — |
| 12–13. Benchmark & capstone | — | [`myautowaf/benchmark.py`](../myautowaf/benchmark.py) | — |

## Run the full test suite

```bash
PYTHONPATH=. pytest -q tests
```
