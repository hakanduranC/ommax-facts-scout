# FACTS Topic Opportunity Scout

Which consumer guide should an editorial team investigate next? A ranking can look compelling even when the evidence is thin. Scout checks the evidence before it scores a topic.

I built the original prototype for the **OMMAX × Burda hackathon**. This standalone edition runs the decision engine on seven fictional proposals. All records are generated in memory. Python 3.11+ is the only requirement.

## Try one decision

```sh
python3 -m scout
python3 -m scout --extra-publisher
```

Watch **Instrument repair shops**. The same three signals initially draw on four independent publishers. Scout puts the proposal on hold. The second command adds a fifth publisher, so the proposal qualifies for ranking. The other six proposals keep their original evidence.

| Fictional proposal | First decision | Why |
| --- | --- | --- |
| Bicycle repair workshops | Validate Next | Passed all five checks and ranked first |
| Instrument repair shops | Monitor | Needs a fifth independent publisher |
| Cargo bike rentals | Deprioritise | Overlaps an existing guide |
| Pottery classes | Deprioritise | Two established guides already publish their assessment methods |
| Refill delivery services | Monitor | No count of potential providers |

## Follow the evidence

```sh
python3 -m scout --json > trace.json
python3 -m unittest -v
```

1. [Synthetic records](scout/demo.py) populate an in-memory SQLite database. Each proposal links to specific signals, publishers and market records.
2. [Five checks](scout/pipeline.py) cover risk, portfolio overlap, market coverage, source quality and missing prerequisites. Each rejection records the reason and what could change it.
3. [Ranking](scout/ranking.py) scores qualifying topics on commercial potential, timing, consumer relevance, gaps in existing coverage and portfolio fit. [Weights and thresholds](scout/config.py) are adjustable. Evidence quality scales the result.
4. [Citation checks](scout/validator.py) compare the record ID, number and reporting period in a generated statement with its source. The [tests](test_scout.py) include wrong dates, invented IDs and a real record borrowed from another topic.

## Scope

The hackathon prototype used DuckDB, a web interface and model-assisted evidence review and writing. This edition isolates the Python decision engine. It uses fixed overlap judgments and template sentences so anyone can reproduce the decisions offline without model credentials. The organizer dataset, cached model responses and private project files are excluded.

A recommendation to validate a topic means an editor should investigate it. The checks cannot establish whether a publisher’s claim is true or whether a new guide would succeed.
