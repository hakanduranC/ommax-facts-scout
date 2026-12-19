"""Candidate -> dossier -> derived values -> five gates -> status.

Everything here is deterministic: the same database gives the same result.
No LLM is called. Thresholds come from config.py.
"""

import re
from collections import defaultdict

from . import config as cfg
from .db import rows

# record type -> (table, primary key, column of the space that lists the IDs)
RECORD_TYPES = {
    "signals": ("signals", "signal_id", "signal_ids"),
    "indicators": ("indicators", "indicator_id", "indicator_ids"),
    "populations": ("populations", "population_id", "population_ids"),
    "competitors": ("competitors", "competitor_id", "competitor_ids"),
    "events": ("events", "event_id", "event_ids"),
    "learnings": ("learnings", "learning_id", "learning_ids"),
    "portfolio": ("portfolio", "project_id", "portfolio_ids"),
}
STATUS_PRIORITY = ["Do Not Pursue", "Deprioritise", "Monitor"]


STEPS = [  # id, label, who does it
    ("candidate", "Candidate", "rules"),
    ("dossier", "Dossier", "rules"),
    ("relevance", "Relevance filter", "fixture"),
    ("gates", "5 gates", "rules"),
    ("ranking", "Ranking", "rules"),
    ("card", "Card", "template"),
    ("validator", "Validator", "rules"),
]
# Record types the relevance filter may drop. Curated links to signals and indicators are trusted;
# where search brought the records in, signals, events and indicators are checked too.
FILTERED_TYPES = ("competitors", "populations", "learnings")
FILTERED_TYPES_SPACE = FILTERED_TYPES + ("events",)  # only its search-found events get a decision
FILTERED_TYPES_SEARCH = FILTERED_TYPES + ("signals", "events", "indicators")
# record types whose sources count for the publisher number of Gate D -> column with the source IDs
SOURCE_COLUMNS = (
    ("signals", "source_ids"),
    ("indicators", "source_id"),
    ("populations", "source_id"),
    ("events", "source_ids"),
)


def filtered_types(candidate):
    """The record types the relevance filter may drop for this candidate."""
    return FILTERED_TYPES_SEARCH if candidate.get("via") == "search" else FILTERED_TYPES_SPACE


def split(cell):
    return [part.strip() for part in (cell or "").split("|") if part.strip()]


# ------------------------------------------------------------------ candidate


def build_dossier(con, candidate):
    """Collect the evidence records of a candidate.

    Three ways: the ID lists of the candidate ("link", or "search" for a candidate
    that search built), records that share its topic_key ("topic"), and the extra
    records that an enrichment pass found for a curated space (`search_ids`, "search").
    The topic way is used only for events, learnings and portfolio, where a
    missing link would hide a date, a precedent or an overlap.
    """
    topic = candidate["topic_key"]
    dossier = {}
    for name, (table, key, _) in RECORD_TYPES.items():
        found = {}
        for via, ids in (
            (candidate.get("via", "link"), candidate["linked_ids"].get(name, [])),
            ("search", candidate.get("search_ids", {}).get(name, [])),
        ):
            for record_id in ids:
                hit = rows(con, f'SELECT * FROM "{table}" WHERE "{key}" = ?', record_id)
                if hit and record_id not in found:
                    found[record_id] = {**hit[0], "_via": via}
        if name in ("events", "portfolio"):
            for row in rows(con, f'SELECT * FROM "{table}" WHERE topic_key = ?', topic):
                found.setdefault(row[key], {**row, "_via": "topic"})
        if name == "learnings":
            for row in rows(con, "SELECT * FROM learnings"):
                if topic in split(row["applies_to_topic_keys"]):
                    found.setdefault(row[key], {**row, "_via": "topic"})
        dossier[name] = list(found.values())
    dossier["taxonomy"] = rows(con, "SELECT * FROM taxonomy WHERE topic_key = ?", topic)[0]

    dossier["sources"] = [
        row
        for sid in sorted(counted_source_ids(candidate, dossier))
        for row in rows(con, "SELECT * FROM sources WHERE source_id = ?", sid)
    ]
    return dossier


def counted_source_ids(candidate, dossier):
    """The source IDs that count for the publisher number of Gate D.

    A record counts only if it came in the candidate's own way: by a curated link for a
    space, by search for a search-built candidate. So a record that an enrichment pass found for a
    curated space never adds a publisher, and records added by topic never did.
    Of the signals, only source-backed ones count.
    """
    own_way = candidate.get("via", "link")
    source_ids = set()
    for name, column in SOURCE_COLUMNS:
        for record in dossier[name]:
            if record["_via"] != own_way:
                continue
            if name == "signals" and record["evidence_status"] != "source_backed_summary":
                continue
            source_ids.update(split(record[column]))
    return source_ids


# ------------------------------------------------------------- derived values


def time_series(indicators):
    """Group indicator rows into series with two or more periods."""
    groups = defaultdict(list)
    for row in indicators:
        if re.search(r"(19|20)\d\d", row["period"]):
            groups[(row["metric"], row["geography"])].append(row)
    series = []
    for (metric, geography), items in groups.items():
        if len(items) < 2:
            continue
        items.sort(key=lambda r: r["period"])
        first, last = float(items[0]["value"]), float(items[-1]["value"])
        change = None if first == 0 else (last - first) / abs(first)
        series.append(
            {
                "metric": metric,
                "label": items[0]["metric_label"],
                "geography": geography,
                "points": [(r["period"], float(r["value"]), r["indicator_id"]) for r in items],
                "unit": items[0]["unit"],
                "change": change,
            }
        )
    return series


def commercial_label(populations, competitors):
    """Our own label, from the two proxies the brief allows: entity count and paid visibility."""
    paying = [c["competitor_id"] for c in competitors if c["provider_pays"].startswith("yes")]
    sized = [p for p in populations if float(p["count"]) >= cfg.PLAUSIBLE_MIN_POPULATION]
    listable = [p for p in sized if p["master_list_availability"] in cfg.LISTABLE_SOURCES]
    if sized and (listable or paying):
        label = "plausible_but_unvalidated"
        basis = [p["population_id"] for p in (listable or sized)] + paying
    elif (
        populations
        and not paying
        and max(float(p["count"]) for p in populations) < cfg.UNLIKELY_MAX_POPULATION
    ):
        label, basis = "unlikely", [p["population_id"] for p in populations]
    else:
        label, basis = "unclear", [p["population_id"] for p in populations] + paying
    return label, basis, paying


def more_cautious(ours, curated):
    order = ["evidenced", "plausible_but_unvalidated", "unclear", "unlikely"]
    if not curated:
        return ours
    return max(ours, curated, key=order.index)


def strong_competitors(competitors):
    return [
        c
        for c in competitors
        if c["coverage"] == "national"
        and c["has_quality_assessment"] == "yes"
        and c["methodology_public"] == "yes"
        and c["competitor_type"] in cfg.CONSUMER_FACING_TYPES
    ]


def market_type(competitors):
    if not competitors:
        return "unknown", []
    strong = strong_competitors(competitors)
    if len(strong) >= cfg.WELL_SERVED_MIN_STRONG_COMPETITORS:
        return "well_served", [c["competitor_id"] for c in strong]
    awards = [
        c
        for c in competitors
        if c["has_seal_or_award"] == "yes"
        and (c["provider_pays"] == "yes_seal_license" or c["methodology_public"] != "yes")
    ]
    if awards:
        return "award_dominated", [c["competitor_id"] for c in awards]
    assessing = [c for c in competitors if c["has_quality_assessment"] == "yes"]
    if not assessing:
        return "directory_dominated", [c["competitor_id"] for c in competitors]
    return "fragmented", [c["competitor_id"] for c in assessing]


def entity_words(text):
    words = set()
    for word in re.findall(r"[a-zäöüß]{4,}", (text or "").lower()):
        word = re.sub(r"(ies)$", "y", word)
        word = re.sub(r"s$", "", word)
        if word not in cfg.GENERIC_ENTITY_WORDS:
            words.add(word)
    return words


def overlapping_products(candidate, portfolio):
    """FACTS products in the same topic that seem to rate the same entity type.

    Word match on the entity description. The relevance filter will replace this.
    """
    wanted = entity_words(candidate["target_entity"])
    hits = []
    for product in portfolio:
        if (
            product["status"] not in cfg.OVERLAP_PORTFOLIO_STATUS
            or product["topic_key"] != candidate["topic_key"]
        ):
            continue
        shared = wanted & entity_words(product["target_entity"] + " " + product["project_name_en"])
        if shared:
            hits.append(
                {
                    "project_id": product["project_id"],
                    "name": product["project_name_en"],
                    "shared_words": sorted(shared),
                }
            )
    return hits


# ---------------------------------------------------------------------- gates


def run_gates(candidate, dossier):
    signals, competitors = dossier["signals"], dossier["competitors"]
    populations, events = dossier["populations"], dossier["events"]
    backed = [s for s in signals if s["evidence_status"] == "source_backed_summary"]
    publishers = sorted({s["publisher"] for s in dossier["sources"]})
    series = time_series(dossier["indicators"])
    past_events = [e for e in events if e["timing"] == "past"]
    upcoming_events = [e for e in events if e["timing"] == "upcoming"]

    ours, basis, paying = commercial_label(populations, competitors)
    final_label = more_cautious(ours, candidate.get("curated_commercial_label"))
    mtype, mtype_ids = market_type(competitors)
    strong = strong_competitors(competitors)
    overlaps = overlapping_products(candidate, dossier["portfolio"])
    # A word match is too rough to set a status (it matched "energy" and "insurance"); it stays in the
    # trace only. The gate reads the answers of the relevance filter, for every product in the dossier.
    # Without these answers nothing is confirmed.
    answers = candidate.get("overlap_answers") or {}
    same = [
        {
            "project_id": p["project_id"],
            "name": p["project_name_en"],
            "status": p["status"],
            "reason": answers[p["project_id"]].get("reason"),
        }
        for p in dossier["portfolio"]
        if answers.get(p["project_id"], {}).get("same_entity_type")
    ]
    confirmed = [
        {k: o[k] for k in ("project_id", "name", "reason")}
        for o in same
        if o["status"] in cfg.OVERLAP_PORTFOLIO_STATUS
    ]
    confirmed_other = [o for o in same if o["status"] not in cfg.OVERLAP_PORTFOLIO_STATUS]
    vulnerable = candidate["topic_key"] in cfg.VULNERABLE_TOPICS

    gates = []

    gates.append(
        {
            "gate": "A",
            "name": "Risk",
            "status_if_fired": "Do Not Pursue",
            "rule": "vulnerable group AND commercial label is unclear or unlikely",
            "fired": vulnerable and final_label in cfg.CAUTIOUS_COMMERCIAL_LABELS,
            "values": {
                "vulnerable_group": vulnerable,
                "commercial_label": final_label,
                "our_label": ours,
                "curated_label": candidate.get("curated_commercial_label"),
            },
            "evidence": basis,
            "to_change": "Show that the organisations in this group would and could license a seal.",
        }
    )
    gates.append(
        {
            "gate": "B",
            "name": "Overlap",
            "status_if_fired": "Deprioritise",
            "rule": "the relevance filter confirmed that a current or to_validate FACTS product in the dossier "
            "rates the same entity type",
            "fired": bool(confirmed),
            "values": {
                "confirmed_products": confirmed,
                "confirmed_products_not_counted": confirmed_other,  # other status, e.g. observed_public
                "possible_products": overlaps,
                "match_method": "the relevance filter judges every FACTS product in the dossier; "
                "the word match (possible_products) is shown for the trace only",
                "products_in_same_topic": [
                    p["project_id"]
                    for p in dossier["portfolio"]
                    if p["topic_key"] == candidate["topic_key"]
                ],
            },
            "evidence": [o["project_id"] for o in confirmed],
            "to_change": "Define an entity type or a consumer decision that the existing product does not cover.",
        }
    )
    gates.append(
        {
            "gate": "C",
            "name": "Market",
            "status_if_fired": "Deprioritise",
            "rule": f"{cfg.WELL_SERVED_MIN_STRONG_COMPETITORS} or more consumer-facing competitors that are national, "
            "assess quality and publish their method",
            "fired": len(strong) >= cfg.WELL_SERVED_MIN_STRONG_COMPETITORS,
            "values": {
                "strong_competitors": len(strong),
                "competitors": len(competitors),
                "market_type": mtype,
            },
            "evidence": [c["competitor_id"] for c in strong],
            "to_change": "Find a consumer question the existing rankings and tests leave unanswered.",
        }
    )
    missing_signals = max(0, cfg.MIN_SOURCE_BACKED_SIGNALS - len(backed))
    missing_publishers = max(0, cfg.MIN_PUBLISHERS - len(publishers))
    gates.append(
        {
            "gate": "D",
            "name": "Evidence",
            "status_if_fired": "Monitor",
            "rule": f"fewer than {cfg.MIN_SOURCE_BACKED_SIGNALS} source-backed signals OR fewer than "
            f"{cfg.MIN_PUBLISHERS} independent publishers",
            "fired": bool(missing_signals or missing_publishers),
            "values": {
                "source_backed_signals": len(backed),
                "signals": len(signals),
                "publishers": len(publishers),
            },
            "evidence": [s["signal_id"] for s in backed],
            "to_change": " and ".join(
                filter(
                    None,
                    [
                        f"{missing_signals} more source-backed signal(s)" if missing_signals else "",
                        f"{missing_publishers} more independent publisher(s)" if missing_publishers else "",
                    ],
                )
            )
            or "",
        }
    )
    only_upcoming = bool(upcoming_events) and not past_events and not series
    gates.append(
        {
            "gate": "E",
            "name": "Prerequisites",
            "status_if_fired": "Monitor",
            "rule": "no population record OR the only drivers are upcoming events",
            "fired": (not populations) or only_upcoming,
            "values": {
                "population_records": len(populations),
                "past_events": len(past_events),
                "upcoming_events": len(upcoming_events),
                "time_series": len(series),
            },
            "evidence": [p["population_id"] for p in populations],
            "to_change": " and ".join(
                filter(
                    None,
                    [
                        "a count of the entities that could be rated" if not populations else "",
                        "a driver that is already in force" if only_upcoming else "",
                    ],
                )
            )
            or "",
        }
    )

    fired = [g for g in gates if g["fired"]]
    status = next((s for s in STATUS_PRIORITY if any(g["status_if_fired"] == s for g in fired)), None)
    derived = {
        "source_backed_signals": len(backed),
        "publishers": publishers,
        "commercial_label": final_label,
        "our_commercial_label": ours,
        "market_type": mtype,
        "market_type_evidence": mtype_ids,
        "paying_precedents": paying,
        "time_series": series,
    }
    return gates, status, derived


# --------------------------------------------------------------- human review


def human_review(candidate, dossier, gates, derived):
    """The eight mandatory triggers of the guardrails, as conditions on the data."""
    gate = {g["gate"]: g for g in gates}
    signals, sources = dossier["signals"], dossier["sources"]
    learnings, populations = dossier["learnings"], dossier["populations"]
    reasons = []

    ymyl = dossier["taxonomy"]["ymyl_default"]
    if ymyl == "yes":
        reasons.append({"trigger": "YMYL topic", "detail": "taxonomy.ymyl_default = yes", "evidence": []})

    weak = []
    unverified = [s for s in signals if s["evidence_status"] in cfg.UNVERIFIED_SIGNAL_STATUS]
    if signals and len(unverified) * 2 > len(signals):
        weak.append("more than half of the signals are unverified")
    if gate["D"]["fired"]:
        weak.append("evidence gate fired")
    snippets = [s for s in sources if s["review_method"] == "search_result_summary"]
    if sources and len(snippets) * 2 > len(sources):
        weak.append("more than half of the sources are search snippets")
    curated = candidate.get("curated_commercial_label")
    if curated and curated != derived["our_commercial_label"]:
        weak.append(
            f"our commercial label ({derived['our_commercial_label']}) differs from the curated one ({curated})"
        )
    if weak:
        reasons.append(
            {
                "trigger": "Evidence incomplete or mostly unverified",
                "detail": "; ".join(weak),
                "evidence": [s["signal_id"] for s in unverified],
            }
        )

    same_topic = gate["B"]["values"]["products_in_same_topic"]
    if same_topic:
        reasons.append(
            {
                "trigger": "Overlap with a FACTS product",
                "detail": "FACTS products in the same topic",
                "evidence": same_topic,
            }
        )
    if learnings:
        reasons.append(
            {
                "trigger": "Similar precedent",
                "detail": "public precedents apply to this topic",
                "evidence": [l["learning_id"] for l in learnings],
            }
        )
    risky = [l for l in learnings if l["risk_category"] in cfg.RISKY_LEARNING_CATEGORIES]
    if risky:
        reasons.append(
            {
                "trigger": "Legal, regulatory or reputational risk",
                "detail": "precedents with risk_category legal, regulatory or reputational",
                "evidence": [l["learning_id"] for l in risky],
            }
        )
    hard = [p for p in populations if p["master_list_availability"] in cfg.HARD_TO_LIST]
    if not populations or len(hard) == len(populations):
        reasons.append(
            {
                "trigger": "Data or master-list feasibility unclear",
                "detail": "no population record"
                if not populations
                else "master list is fragmented or not known",
                "evidence": [p["population_id"] for p in hard],
            }
        )
    if derived["commercial_label"] != "evidenced":
        reasons.append(
            {
                "trigger": "Commercial case rests on assumptions",
                "detail": f"commercial label is {derived['commercial_label']}",
                "evidence": [],
            }
        )
    if candidate["topic_key"] in cfg.VULNERABLE_TOPICS:
        reasons.append(
            {
                "trigger": "Vulnerable target group",
                "detail": "a paid seal could look like pay-to-play",
                "evidence": [],
            }
        )
    return {"required": bool(reasons), "reasons": reasons, "ymyl": ymyl}


# ------------------------------------------------------------------- evaluate


def apply_relevance(dossier, relevance, candidate):
    """Mark each record as kept or dropped, and return the dossier the rules will read.

    `relevance` comes from the relevance filter:
      {"decisions": {record_id: {"keep": bool, "reason": str}}, "overlaps": {project_id: {"same_entity_type": bool, "reason": str}}}
    Without it every record is kept. A decision is used only for the record types that may be
    filtered for this candidate (see filtered_types). The sources of a dropped record no longer count.
    """
    decisions = (relevance or {}).get("decisions", {})
    filtered = filtered_types(candidate)
    kept = dict(dossier)
    for name in RECORD_TYPES:
        for record in dossier[name]:
            decision = decisions.get(record[RECORD_TYPES[name][1]]) if name in filtered else None
            record["_kept"] = True if decision is None else bool(decision["keep"])
            record["_reason"] = None if decision is None else decision.get("reason")
        kept[name] = [r for r in dossier[name] if r["_kept"]]
    still_counted = counted_source_ids(candidate, kept)
    kept["sources"] = [s for s in dossier["sources"] if s["source_id"] in still_counted]
    return kept


def evaluate(con, candidate, relevance=None, dossier=None):
    """Run one candidate through dossier, relevance marks, gates and human review.

    Pass `dossier` if it was already built (the relevance filter needs it first).
    """
    if dossier is None:
        dossier = build_dossier(con, candidate)
    kept = apply_relevance(dossier, relevance, candidate)
    if relevance is not None:
        candidate = {**candidate, "overlap_answers": relevance.get("overlaps", {})}
    gates, status, derived = run_gates(candidate, kept)
    review = human_review(candidate, kept, gates, derived)
    fired = [g["gate"] for g in gates if g["fired"]]

    record_count = sum(len(dossier[name]) for name in RECORD_TYPES)
    dropped = sum(1 for name in RECORD_TYPES for r in dossier[name] if not r["_kept"])
    summary = {
        "candidate": f"{candidate['topic_key'].replace('_', ' ')} · "
        + {"space": "from the curated list", "discovered": "found by the tool", "live": "typed in"}.get(
            candidate["origin"], candidate["origin"]
        ),
        "dossier": f"{record_count} records, {len(dossier['sources'])} sources",
        "relevance": "not run yet"
        if relevance is None
        else f"{record_count - dropped} kept, {dropped} dropped",
        "gates": ("fired: " + ", ".join(fired)) if fired else "all 5 passed",
        "ranking": "not ranked: a gate fired" if fired else "pending",
        "card": "no card" if fired else "pending",
        "validator": "no card" if fired else "pending",
    }
    state = {
        "candidate": "done",
        "dossier": "done",
        "relevance": "skipped" if relevance is None else "done",
        "gates": "done",
    }
    for step in ("ranking", "card", "validator"):
        state[step] = "skipped" if fired else "pending"

    return {
        "id": candidate["id"],
        "origin": candidate["origin"],
        "topic_key": candidate["topic_key"],
        "title": candidate["title"],
        "target_entity": candidate["target_entity"],
        "target_user": candidate["target_user"],
        "consumer_problem": candidate["consumer_problem"],
        "status": status or "Passed all gates",
        "fired_gates": fired,
        "what_would_change_it": [g["to_change"] for g in gates if g["fired"] and g["to_change"]],
        "steps": [
            {"id": i, "label": label, "actor": actor, "state": state[i], "summary": summary[i]}
            for i, label, actor in STEPS
        ],
        "search": candidate.get("search"),
        "dossier": {
            name: [
                {"id": r[key], "via": r["_via"], "kept": r["_kept"], "reason": r["_reason"]}
                for r in dossier[name]
            ]
            for name, (_, key, _) in RECORD_TYPES.items()
        }
        | {"sources": [s["source_id"] for s in dossier["sources"]]},
        "gates": gates,
        "derived": derived,
        "human_review": review,
        "ranking": None,
        "card": None,
        "validator": None,
        "curated_notes": candidate.get("curated_notes", {}),
    }
