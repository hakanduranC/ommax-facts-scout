"""Ranking of the candidates that passed all five gates.

Five dimension scores, 0-100, one per mandatory dimension of the brief:
Consumer relevance, Timing, White space, Portfolio fit, Commercial.
Each score is computed from real quantities in the kept evidence (people
affected, dates of laws, number of organisations, ...), scaled between fixed
anchors from config.py. The total is the weighted sum, multiplied by an
evidence factor (thin evidence lowers it). Risk is never part of the score.

The synthetic indicator roles are fixed for this offline demo.
"""

from datetime import date

from . import config as cfg
from .db import rows
from .pipeline import time_series

TABLE_KEYS = {
    "signals": "signal_id",
    "indicators": "indicator_id",
    "populations": "population_id",
    "competitors": "competitor_id",
    "events": "event_id",
    "learnings": "learning_id",
    "portfolio": "project_id",
}
MARKET_WORDS = {
    "directory_dominated": "directory-dominated",
    "award_dominated": "award-dominated",
    "fragmented": "fragmented",
    "unknown": "unknown",
    "well_served": "well served",
}


def clamp(value, low=0.0, high=1.0):
    return max(low, min(high, value))


def percentile(value, distribution):
    """Share of the values in `distribution` that are not larger than `value` (0-1)."""
    if not distribution:
        return 0.0
    return sum(1 for other in distribution if other <= value) / len(distribution)


def event_weight(event):
    """Newer events count more; events more than UPCOMING_MONTHS ahead count nothing."""
    distance = months_between(event["event_date"], cfg.SNAPSHOT_DATE)  # > 0 = in the past
    if distance < 0 and -distance > cfg.UPCOMING_MONTHS:
        return 0.0
    return cfg.EVENT_TYPE_WEIGHT.get(event["event_type"], 0.4) * 0.5 ** (
        abs(distance) / cfg.EVENT_HALF_LIFE_MONTHS
    )


def last_step(points):
    """Relative change between the last two points of a series, or None."""
    if len(points) < 2 or points[-2][1] == 0:
        return None
    return (points[-1][1] - points[-2][1]) / abs(points[-2][1])


def references(con, roles):
    """The reference distributions, one per kind of quantity. Each comes from its own table."""
    indicators = rows(con, "SELECT * FROM indicators")
    reach = {
        role: sorted(float(i["value"]) for i in indicators if roles.get(i["metric"]) == role)
        for role in cfg.REACH_ROLES
    }
    steps = []
    for series in time_series(indicators):
        step = last_step(series["points"])
        if step is not None and roles.get(series["metric"], "other") != "other":
            steps.append(abs(step))
    momentum = {}
    for event in rows(con, "SELECT * FROM events"):
        momentum[event["topic_key"]] = momentum.get(event["topic_key"], 0.0) + event_weight(event)
    topics = [t["topic_key"] for t in rows(con, "SELECT topic_key FROM taxonomy")]
    return {
        "populations": sorted(float(p["count"]) for p in rows(con, "SELECT count FROM populations")),
        "reach": reach,
        "movement": sorted(steps),
        "momentum": sorted(momentum.get(topic, 0.0) for topic in topics),
    }


def months_between(day_a, day_b):
    a, b = date.fromisoformat(day_a), date.fromisoformat(day_b)
    return (b.year - a.year) * 12 + (b.month - a.month) + (b.day - a.day) / 30


def number(value):
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:g}"


def kept_records(con, result, name):
    ids = [item["id"] for item in result["dossier"][name] if item["kept"]]
    if not ids:
        return []
    marks = ", ".join("?" for _ in ids)
    found = rows(con, f'SELECT * FROM "{name}" WHERE "{TABLE_KEYS[name]}" IN ({marks})', *ids)
    return sorted(found, key=lambda r: r[TABLE_KEYS[name]])


def dimension(name, value, reason, measures, evidence):
    return {
        "name": name,
        "score": round(100 * clamp(value)),
        "max": 100,
        "weight": cfg.RANKING_WEIGHTS[name],
        "reason": reason,
        "measures": measures,
        "evidence": sorted({e for e in evidence if e}),
    }


# ---------------------------------------------------------------- dimensions


def adjustment(share):
    """Points to add or subtract for a figure that is known: 0 at the median, +/- ADJUSTMENT_POINTS at the ends."""
    return (share - 0.5) * 2 * cfg.ADJUSTMENT_POINTS


def signed(points):
    return f"{points:+.0f} points"


def consumer_relevance(result, signals, indicators, roles, taxonomy, refs):
    stakes = cfg.STAKES.get(taxonomy["ymyl_default"], 0.3)
    need = [
        s
        for s in signals
        if s["evidence_status"] == "source_backed_summary" and s["signal_type"] in cfg.NEED_SIGNAL_TYPES
    ]
    need_part = min(len(need), cfg.NEED_SIGNALS_FOR_FULL) / cfg.NEED_SIGNALS_FOR_FULL
    parts = cfg.RELEVANCE_PARTS
    base = 100 * (parts["stakes"] * stakes + parts["need"] * need_part)
    reach_rows = [
        (percentile(float(i["value"]), refs["reach"][roles[i["metric"]]]), i)
        for i in indicators
        if roles.get(i["metric"]) in cfg.REACH_ROLES
    ]
    reach, biggest = max(
        reach_rows, key=lambda pair: (pair[0], pair[1]["indicator_id"]), default=(None, None)
    )
    extra = adjustment(reach) if biggest else 0.0
    measures = [
        {
            "label": "How consequential the decision is (YMYL)",
            "value": taxonomy["ymyl_default"],
            "id": None,
            "source": "topic_taxonomy · ymyl_default",
            "effect": f"{parts['stakes']:.0%} of this score",
        },
        {
            "label": "Source-backed signals of a consumer need",
            "value": f"{len(need)} (3 give the full part)",
            "id": need[0]["signal_id"] if need else None,
            "source": "signals · signal_type, evidence_status",
            "effect": f"{parts['need']:.0%} of this score",
        },
        {
            "label": "Market indicator: people or decisions affected",
            "value": (
                f"{number(float(biggest['value']))} {biggest['unit']} · {biggest['metric_label']} ({biggest['period']}); "
                f"larger than {reach:.0%} of all {roles[biggest['metric']].replace('_', ' ')} figures in the dataset"
                if biggest
                else "no figure in the evidence"
            ),
            "id": biggest["indicator_id"] if biggest else None,
            "source": "market_indicators · value, period",
            "effect": f"adjustment {signed(extra)}" if biggest else "not known: no effect",
        },
    ]
    reason = f"YMYL {taxonomy['ymyl_default']}; {len(need)} need signal(s)"
    reason += (
        f"; {number(float(biggest['value']))} {biggest['unit']} affected ({signed(extra)})."
        if biggest
        else "; no figure on how many consumers face this decision (no effect)."
    )
    return dimension(
        "Consumer relevance",
        (base + extra) / 100,
        reason,
        measures,
        [s["signal_id"] for s in need] + ([biggest["indicator_id"]] if biggest else []),
    )


def timing(result, events, roles, refs):
    weighted = [(event_weight(event), event) for event in events]
    weighted = [pair for pair in weighted if pair[0] > 0]
    weighted.sort(key=lambda pair: (-pair[0], pair[1]["event_id"]))
    momentum = sum(weight for weight, _ in weighted)
    momentum_share = percentile(momentum, refs["momentum"]) if weighted else 0.0
    moves = []
    for series in result["derived"]["time_series"]:
        step = last_step(series["points"])
        if roles.get(series["metric"], "other") == "other" or step is None:
            continue
        moves.append((abs(step), step, series))
    moves.sort(key=lambda m: (-m[0], m[2]["metric"]))
    strongest = moves[0] if moves else None
    movement_share = percentile(strongest[0], refs["movement"]) if strongest else None
    extra = adjustment(movement_share) if strongest else 0.0
    measures = [
        {
            "label": "Regulatory events: momentum",
            "value": (
                f"{len(weighted)} dated event(s), recency-weighted sum {momentum:.1f}; "
                f"more than {momentum_share:.0%} of all topics"
            ),
            "id": None,
            "source": "regulatory_events · event_date, event_type, timing",
            "effect": "100% of this score",
        }
    ]
    measures += [
        {
            "label": f"{event['event_type'].replace('_', ' ')} · {event['event_date']}",
            "value": f"{event['title']} (weight {weight:.2f})",
            "id": event["event_id"],
            "source": "regulatory_events",
            "effect": "part of the momentum",
        }
        for weight, event in weighted[:4]
    ]
    if strongest:
        _, step, series = strongest
        measures.append(
            {
                "label": "Market indicator: strongest recent movement",
                "value": (
                    f"{series['label']}: {number(series['points'][-2][1])} ({series['points'][-2][0]}) "
                    f"to {number(series['points'][-1][1])} ({series['points'][-1][0]}), {step:+.0%}; "
                    f"more than {movement_share:.0%} of all series"
                ),
                "id": series["points"][-1][2],
                "source": "market_indicators · metric, period, value",
                "effect": f"adjustment {signed(extra)}",
            }
        )
    else:
        measures.append(
            {
                "label": "Recent movement of the market figures",
                "value": "no time series with two points",
                "id": None,
                "source": "market_indicators",
                "effect": "not known: no effect",
            }
        )
    reason = (
        f"{len(weighted)} dated event(s), recency-weighted sum {momentum:.1f} "
        f"(more than {momentum_share:.0%} of all topics)"
    )
    reason += (
        f"; strongest recent movement {strongest[1]:+.0%} ({signed(extra)})."
        if strongest
        else "; no time series with two points (no effect)."
    )
    evidence = [event["event_id"] for _, event in weighted] + (
        [strongest[2]["points"][-1][2], strongest[2]["points"][-2][2]] if strongest else []
    )
    return dimension("Timing", momentum_share + extra / 100, reason, measures, evidence)


def white_space(result, competitors):
    market = result["derived"]["market_type"]
    facing = [c for c in competitors if c["competitor_type"] in cfg.CONSUMER_FACING_TYPES]
    strong = [
        c
        for c in facing
        if c["coverage"] == "national"
        and c["has_quality_assessment"] == "yes"
        and c["methodology_public"] == "yes"
    ]
    assessing = [c for c in facing if c["has_quality_assessment"] == "yes"]
    if not competitors:
        value = cfg.WHITE_SPACE_UNKNOWN / 100
        reason = "No relevant competitor record. That is unknown, not an empty market."
    else:
        share = len(assessing) / len(facing) if facing else 0.0
        value = (
            1 - (cfg.WHITE_SPACE_STRONG_PENALTY if strong else 0) - cfg.WHITE_SPACE_QUALITY_PENALTY * share
        )
        reason = (
            f"{len(competitors)} relevant competitor(s); {len(assessing)} of {len(facing)} consumer-facing ones "
            f"assess quality; market type {MARKET_WORDS[market]}."
        )
    not_known = [c for c in competitors if c["has_quality_assessment"] == "unknown"]
    if not_known:
        reason += (
            f" For {len(not_known)} of {len(competitors)} competitors the quality assessment is unknown "
            "in the data; unknown is not the same as none, so this score may be too high."
        )
    measures = [
        {
            "label": "Relevant competitors",
            "value": str(len(competitors)),
            "id": None,
            "source": "competitors",
            "effect": "none of them: fixed 50 (unknown)" if not competitors else "start at 100",
        },
        {
            "label": "Consumer-facing competitors that assess quality",
            "value": f"{len(assessing)} of {len(facing)}",
            "id": None,
            "source": "competitors · has_quality_assessment, competitor_type",
            "effect": f"minus {cfg.WHITE_SPACE_QUALITY_PENALTY * 100:.0f} times this share",
        },
        {
            "label": "Strong national competitors with a public methodology",
            "value": str(len(strong)),
            "id": strong[0]["competitor_id"] if strong else None,
            "source": "competitors · coverage, methodology_public",
            "effect": f"minus {cfg.WHITE_SPACE_STRONG_PENALTY * 100:.0f} if there is one",
        },
        {
            "label": "Competitors with unknown quality assessment",
            "value": f"{len(not_known)} of {len(competitors)}",
            "id": not_known[0]["competitor_id"] if not_known else None,
            "source": "competitors · has_quality_assessment",
            "effect": "not counted; a question for the feasibility study",
        },
        {
            "label": "Market type",
            "value": MARKET_WORDS[market],
            "id": None,
            "source": "competitors",
            "effect": "label only",
        },
    ]
    return dimension("White space", value, reason, measures, [c["competitor_id"] for c in competitors])


def portfolio_fit(con, result, taxonomy):
    live = rows(
        con,
        "SELECT p.project_id, p.project_name_en, p.topic_key, p.brand, t.domain FROM portfolio p "
        "JOIN taxonomy t ON t.topic_key = p.topic_key WHERE p.status IN ('current', 'to_validate') "
        "ORDER BY p.project_id",
    )
    same_topic = [p for p in live if p["topic_key"] == result["topic_key"]]
    same_domain = [
        p for p in live if p["domain"] == taxonomy["domain"] and p["topic_key"] != result["topic_key"]
    ]
    parts = cfg.PORTFOLIO_PARTS
    value = parts["same_topic"] * clamp(len(same_topic) / cfg.PORTFOLIO_SAME_TOPIC_FOR_FULL) + parts[
        "same_domain"
    ] * clamp(len(same_domain) / cfg.PORTFOLIO_SAME_DOMAIN_FOR_FULL)
    names = ", ".join(p["project_name_en"] for p in same_topic[:3]) or "none"
    measures = [
        {
            "label": "Portfolio products in the same topic_key (no confirmed overlap)",
            "value": f"{len(same_topic)}: {names}",
            "id": same_topic[0]["project_id"] if same_topic else None,
            "source": "portfolio · topic_key, status",
            "effect": f"{parts['same_topic']:.0%} of this score (2 give the full part)",
        },
        {
            "label": f"Portfolio products in the same domain ({taxonomy['domain']})",
            "value": str(len(same_domain)),
            "id": same_domain[0]["project_id"] if same_domain else None,
            "source": "portfolio, topic_taxonomy · domain",
            "effect": f"{parts['same_domain']:.0%} of this score (3 give the full part)",
        },
        {
            "label": "Example brand",
            "value": taxonomy["likely_facts_brand"] or "none named",
            "id": None,
            "source": "topic_taxonomy · likely_facts_brand",
            "effect": "shown only; every topic has one",
        },
    ]
    reason = f"{len(same_topic)} portfolio product(s) in the same topic_key, {len(same_domain)} more in the domain ({taxonomy['domain']})."
    return dimension(
        "Portfolio fit", value, reason, measures, [p["project_id"] for p in (same_topic + same_domain)[:6]]
    )


def commercial(result, populations, competitors, refs):
    paying = [c for c in competitors if c["provider_pays"].startswith("yes")]
    via = {item["id"]: item["via"] for item in result["dossier"]["populations"]}
    curated = [p for p in populations if via.get(p["population_id"]) != "search"]
    only_search = result["origin"] == "space" and populations and not curated
    pool = curated or populations
    note = ""
    if pool:
        biggest = max(pool, key=lambda p: (float(p["count"]), p["population_id"]))
        count = float(biggest["count"])
        size = percentile(count, refs["populations"])
        listable = cfg.LISTABILITY.get(biggest["master_list_availability"], 0.1)
        note = f"larger than {size:.0%} of all entity counts in the dataset"
        if only_search:  # no curated count; search found one, often a broad superset
            size *= cfg.SEARCH_FOUND_POPULATION_FACTOR
            note += "; found by search only, so it counts half"
    else:
        biggest, count, size, listable = None, 0, 0.0, 0.0
    parts = cfg.COMMERCIAL_PARTS
    value = parts["size"] * size + parts["listable"] * listable + parts["paying"] * (1 if paying else 0)
    measures = [
        {
            "label": "Entity population (organisations that could be rated)",
            "value": (
                f"{number(count)} {biggest['entity_type']} ({biggest['period']}); {note}"
                if biggest
                else "no count in the evidence"
            ),
            "id": biggest["population_id"] if biggest else None,
            "source": "entity_populations · count",
            "effect": f"{parts['size']:.0%} of this score",
        },
        {
            "label": "Where a master list could come from",
            "value": (
                f"{biggest['master_list_availability'].replace('_', ' ')} · {biggest['master_list_source']}"
                if biggest
                else "not known"
            ),
            "id": biggest["population_id"] if biggest else None,
            "source": "entity_populations · master_list_availability",
            "effect": f"{parts['listable']:.0%} of this score",
        },
        {
            "label": "Competitors where providers already pay (provider_pays)",
            "value": str(len(paying)),
            "id": paying[0]["competitor_id"] if paying else None,
            "source": "competitors · provider_pays",
            "effect": f"{parts['paying']:.0%} of this score",
        },
    ]
    if biggest:
        reason = (
            f"entity population {number(count)}, master list: "
            f"{biggest['master_list_availability'].replace('_', ' ')}; {len(paying)} paying precedent(s). "
            "Willingness to buy a seal stays a hypothesis."
        )
    else:
        reason = "No count of organisations that could be rated."
    evidence = ([biggest["population_id"]] if biggest else []) + [c["competitor_id"] for c in paying]
    return dimension("Commercial", value, reason, measures, evidence)


def evidence_factor(con, result, signals):
    publishers = len(result["derived"]["publishers"])
    source_ids = result["dossier"]["sources"]
    reviewed = 0
    if source_ids:
        marks = ", ".join("?" for _ in source_ids)
        reviewed = rows(
            con,
            f"SELECT COUNT(*) AS n FROM sources WHERE review_method = 'page_review' "
            f"AND source_id IN ({marks})",
            *source_ids,
        )[0]["n"]
    page_share = reviewed / len(source_ids) if source_ids else 0.0
    backed = [s for s in signals if s["evidence_status"] == "source_backed_summary"]
    linked = [s for s in backed if s["indicator_ids"] or s["event_ids"]]
    corroborated = len(linked) / len(backed) if backed else 0.0
    parts = cfg.EVIDENCE_PARTS
    quality = (
        parts["publishers"] * clamp(publishers / cfg.PUBLISHERS_FOR_FULL)
        + parts["page_reviewed"] * page_share
        + parts["corroborated"] * corroborated
    )
    factor = cfg.EVIDENCE_FACTOR_MIN + (1 - cfg.EVIDENCE_FACTOR_MIN) * quality
    kept = [item for name in TABLE_KEYS for item in result["dossier"][name] if item["kept"]]
    by_search = [item for item in kept if item["via"] == "search"]
    reason = (
        f"{publishers} independent publishers; {page_share:.0%} of the sources were read in full; "
        f"{len(linked)} of {len(backed)} source-backed signals are tied to a number or a date"
    )
    if kept and len(by_search) / len(kept) > cfg.SEARCH_SHARE_LIMIT:
        factor -= cfg.SEARCH_PENALTY
        reason += f"; {len(by_search)} of {len(kept)} records were found by search, not by curated links"
    return round(factor, 3), reason + "."


# ------------------------------------------------------------------- scoring


def score_candidate(con, result, roles=None, refs=None):
    roles = roles if roles is not None else {"annual_requests": "annual_decisions"}
    taxonomy = rows(con, "SELECT * FROM taxonomy WHERE topic_key = ?", result["topic_key"])[0]
    signals = kept_records(con, result, "signals")
    competitors = kept_records(con, result, "competitors")
    refs = refs if refs is not None else references(con, roles)
    scores = [
        consumer_relevance(result, signals, kept_records(con, result, "indicators"), roles, taxonomy, refs),
        timing(result, kept_records(con, result, "events"), roles, refs),
        white_space(result, competitors),
        portfolio_fit(con, result, taxonomy),
        commercial(result, kept_records(con, result, "populations"), competitors, refs),
    ]
    factor, factor_reason = evidence_factor(con, result, signals)
    return {
        "eligible": True,
        "total": weighted_total(scores, cfg.RANKING_WEIGHTS, factor),
        "max": 100,
        "evidence_factor": factor,
        "evidence_reason": factor_reason,
        "not_eligible_because": [],
        "evidence_sources": "sources · publisher, review_method; signals · indicator_ids, event_ids",
        "scores": scores,
    }


def weighted_total(scores, weights, factor):
    return round(sum(weights[s["name"]] * s["score"] for s in scores) * factor, 1)


def set_step(result, step_id, state, summary):
    for step in result["steps"]:
        if step["id"] == step_id:
            step.update(state=state, summary=summary)


def pick_shortlist(passed, total_of):
    """Best total first, at most one per topic, at most SHORTLIST_SIZE. Returns (shortlist, reasons by id)."""
    shortlist, topics, reasons = [], {}, {}
    for result in sorted(passed, key=lambda r: (-total_of(r), r["id"])):
        ranking = result["ranking"]
        if not ranking["eligible"]:
            reasons[result["id"]] = ranking["not_eligible_because"]
        elif cfg.ONE_PER_TOPIC and result["topic_key"] in topics:
            reasons[result["id"]] = [
                f"Ranked below {topics[result['topic_key']]} in the same topic; the shortlist takes one per topic."
            ]
        elif len(shortlist) >= cfg.SHORTLIST_SIZE:
            reasons[result["id"]] = [f"Outside the top {cfg.SHORTLIST_SIZE} by total score."]
        else:
            shortlist.append(result)
            topics[result["topic_key"]] = result["id"]
    return shortlist, reasons


def rank_all(con, results):
    """Score every candidate that passed all gates and give the final status."""
    roles = {"annual_requests": "annual_decisions"}
    refs = references(con, roles)
    passed = [r for r in results if not r["fired_gates"]]
    for result in passed:
        result["ranking"] = score_candidate(con, result, roles, refs)
    shortlist, reasons = pick_shortlist(passed, lambda r: r["ranking"]["total"])
    for place, result in enumerate(shortlist, start=1):
        result["status"] = "Validate Next"
        result["ranking"]["rank"] = place
        set_step(result, "ranking", "done", f"score {result['ranking']['total']:g} of 100 · rank {place}")
    for result in passed:
        if result["id"] in reasons:
            result["status"] = "Monitor"
            result["what_would_change_it"] = reasons[result["id"]]
            set_step(
                result, "ranking", "done", f"score {result['ranking']['total']:g} of 100 · not shortlisted"
            )
            set_step(result, "card", "skipped", "no card")
            set_step(result, "validator", "skipped", "no card")
    return shortlist


def sensitivity(results):
    """The shortlist under other weightings. Shows how much the result depends on the weights."""
    passed = [r for r in results if r.get("ranking")]
    out = []
    for name, weights in {
        "Commercial and Timing first (used)": cfg.RANKING_WEIGHTS,
        **cfg.SENSITIVITY_WEIGHTS,
    }.items():
        totals = {
            r["id"]: weighted_total(r["ranking"]["scores"], weights, r["ranking"]["evidence_factor"])
            for r in passed
        }
        shortlist, _ = pick_shortlist(passed, lambda r, values=totals: values[r["id"]])
        out.append(
            {
                "name": name,
                "weights": {k: round(v, 3) for k, v in weights.items()},
                "shortlist": [{"id": r["id"], "total": totals[r["id"]]} for r in shortlist],
            }
        )
    return out
