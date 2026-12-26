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
| 10. Incident links | [10-incident-links.md](docs/10-incident-links.md) | [`myautowaf/links.py`](../myautowaf/links.py) | — |
| 11. Tiered investigation | [11-tiered-investigation.md](docs/11-tiered-investigation.md) | [`myautowaf/investigation.py`](../myautowaf/investigation.py) | — |
| 12. Benchmark | [12-benchmark.md](docs/12-benchmark.md) | [`myautowaf/benchmark.py`](../myautowaf/benchmark.py) | [Lab reader](../myautowaf/lab.py) |
| 13. Capstone | [13-capstone.md](docs/13-capstone.md) | [`myautowaf/capstone.py`](../myautowaf/capstone.py) | [Integration tests](../tests/test_integration.py) |

## Run the full test suite

```bash
PYTHONPATH=. pytest -q tests
```
