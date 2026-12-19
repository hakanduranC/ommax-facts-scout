"""An entirely fictional market, built in memory for each run."""

import sqlite3
from contextlib import closing

from .pipeline import evaluate
from .ranking import rank_all, set_step
from .validator import validate_card

# key, title, provider count, number of independent publishers, market scenario
TOPICS = (
    ("repairs", "Bicycle repair workshops", 2300, 6, "open"),
    ("reuse", "Tool libraries", 820, 5, "open"),
    ("music", "Instrument repair shops", 1650, 4, "thin"),
    ("lessons", "Pottery classes", 1800, 6, "crowded"),
    ("sharing", "Cargo bike rentals", 1570, 5, "overlap"),
    ("delivery", "Refill delivery services", None, 5, "unknown"),
    ("debt_and_credit", "Debt advice services", 90, 5, "sensitive"),
)


def fixture(con, extra_publisher=False):
    """Create records from scratch. The review of product overlap is simulated."""
    con.executescript("""
        CREATE TABLE records(id TEXT PRIMARY KEY, tbl TEXT);
        CREATE TABLE taxonomy(topic_key TEXT PRIMARY KEY, domain, ymyl_default, likely_facts_brand);
        CREATE TABLE sources(source_id TEXT PRIMARY KEY, publisher, review_method);
        CREATE TABLE signals(signal_id TEXT PRIMARY KEY, signal_type, evidence_status, source_ids, indicator_ids, event_ids, summary);
        CREATE TABLE populations(population_id TEXT PRIMARY KEY, count, master_list_availability, period, source_id, entity_type, master_list_source);
        CREATE TABLE events(event_id TEXT PRIMARY KEY, topic_key, timing, event_type, event_date, title, source_ids);
        CREATE TABLE indicators(indicator_id TEXT PRIMARY KEY, metric, metric_label, value, unit, period, geography, source_id);
        CREATE TABLE learnings(learning_id TEXT PRIMARY KEY, applies_to_topic_keys, risk_category);
        CREATE TABLE competitors(competitor_id TEXT PRIMARY KEY, coverage, has_quality_assessment, methodology_public,
            competitor_type, provider_pays, has_seal_or_award);
        CREATE TABLE portfolio(project_id TEXT PRIMARY KEY, project_name_en, topic_key, brand, status, target_entity);
    """)

    def insert(table, *values):
        marks = ",".join("?" for _ in values)
        con.execute(f"INSERT INTO {table} VALUES ({marks})", values)
        if table != "taxonomy":
            con.execute("INSERT INTO records VALUES (?,?)", (values[0], table))
        return values[0]

    candidates = []
    for index, (key, title, count, publishers, scenario) in enumerate(TOPICS, 1):
        insert("taxonomy", key, "community", "yes" if scenario == "sensitive" else "no", "Demo Review")
        if scenario == "thin" and extra_publisher:
            publishers += 1
        sources = [
            insert("sources", f"src-{key}-{n}", f"Sample Journal {n}", "page_review")
            for n in range(publishers)
        ]
        event = insert(
            "events",
            f"event-{key}",
            key,
            "past",
            "policy_programme",
            f"2026-{10 - index:02d}-01",
            "Fictional city programme",
            sources[0],
        )
        signals = [
            insert(
                "signals",
                f"signal-{key}-{n}",
                "consumer_need",
                "source_backed_summary",
                "|".join(sources[n::3]),
                "",
                event,
                message,
            )
            for n, message in enumerate(("Unclear fees", "Long waiting times", "Limited coverage"))
        ]
        linked = {"signals": signals, "events": [event]}
        if count is not None:
            linked["populations"] = [
                insert(
                    "populations",
                    f"pop-{key}",
                    str(count),
                    "public_register",
                    "2026",
                    sources[0],
                    title,
                    "Demo register",
                )
            ]
        if scenario == "crowded":
            linked["competitors"] = [
                insert("competitors", f"guide-{n}", "national", "yes", "yes", "media_ranking", "no", "no")
                for n in range(2)
            ]
        if scenario == "overlap":
            insert("portfolio", "prior-guide", title, key, "Demo Review", "current", title)
        candidates.append(
            {
                "id": key,
                "topic_key": key,
                "title": title,
                "target_entity": title,
                "origin": "space",
                "target_user": "Residents",
                "consumer_problem": "Which local provider should I choose?",
                "linked_ids": linked,
            }
        )
    return candidates


def run(extra_publisher=False):
    with closing(sqlite3.connect(":memory:")) as con:
        candidates = fixture(con, extra_publisher)
        relevance = {"overlaps": {"prior-guide": {"same_entity_type": True, "reason": "Identical target"}}}
        results = [evaluate(con, c, relevance) for c in candidates]
        for result in rank_all(con, results):
            pid = result["dossier"]["populations"][0]["id"]
            count, year = con.execute(
                "SELECT count, period FROM populations WHERE population_id=?", (pid,)
            ).fetchone()
            statement = {"text": f"The register listed {count} providers in {year}.", "ids": [pid]}
            result["card"] = {"facts": [statement]}
            result["validator"] = validate_card(con, result["card"], {pid})
            set_step(result, "card", "done", statement["text"])
            passed = result["validator"]["passed"]
            set_step(result, "validator", "done" if passed else "failed", "Checked ID, quantity and period")
        return results
