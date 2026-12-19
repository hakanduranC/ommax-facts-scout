SNAPSHOT_DATE = "2026-10-01"  # date of the dataset; "past" and "upcoming" are relative to it

# Gate A - Risk
VULNERABLE_TOPICS = {"debt_and_credit", "childcare_schools", "end_of_life", "mental_health"}
CAUTIOUS_COMMERCIAL_LABELS = {"unclear", "unlikely"}

# Gate B - Overlap
OVERLAP_PORTFOLIO_STATUS = {"current", "to_validate"}

# Gate C - Market
CONSUMER_FACING_TYPES = {
    "media_ranking",
    "consumer_test",
    "comparison_portal",
    "review_platform",
    "seal_or_certification",
    "association_award",
}
WELL_SERVED_MIN_STRONG_COMPETITORS = 2

# Gate D - Evidence
MIN_SOURCE_BACKED_SIGNALS = 3
MIN_PUBLISHERS = 5

# Commercial label
PLAUSIBLE_MIN_POPULATION = 1000
UNLIKELY_MAX_POPULATION = 300
LISTABLE_SOURCES = {
    "public_register",
    "chamber_directory",
    "association_member_list",
    "commercial_database",
}
HARD_TO_LIST = {"fragmented", "none_known"}

# Human review
RISKY_LEARNING_CATEGORIES = {"legal", "regulatory", "reputational"}
UNVERIFIED_SIGNAL_STATUS = {"curated_unverified", "derived_hypothesis"}

# Words that say nothing about the entity type (used by the overlap match)
GENERIC_ENTITY_WORDS = {
    "provider",
    "service",
    "business",
    "company",
    "firm",
    "organisation",
    "organization",
    "specialised",
    "specialized",
    "independent",
    "private",
    "public",
    "licensed",
    "other",
    "with",
    "from",
    "that",
    "their",
    "this",
    "such",
    "also",
    "incl",
    "including",
    "local",
    "regional",
    "national",
    "german",
    "germany",
    "small",
    "large",
    "medium",
    "sized",
    "home",
    "homes",
    "centre",
    "center",
    "advice",
    "actor",
    "entity",
    "entities",
    "target",
    "status",
    "data",
    "source",
    "validate",
    "list",
    "partner",
    "operator",
    "team",
    "office",
}

# ---------------------------------------------------------------- Ranking
# Five dimension scores (0-100), one per mandatory dimension of the brief.
# Each score is built from real quantities in the data. A quantity is never compared across
# tables: each one is normalised inside its own source, as a percentile. "0.71" means
# "larger than 71% of all values of this kind in the dataset" (all entity counts, all
# figures with the same role, the event momentum of all topics, all time-series steps).
# Total = weighted sum x evidence factor. Risk is never a score.

# Weights of the five dimensions (must sum to 1). Commercial and Timing weigh most:
# the seal is the revenue engine, and a dated driver is what makes a topic urgent now.
RANKING_WEIGHTS = {
    "Commercial": 0.30,
    "Timing": 0.30,
    "Consumer relevance": 0.15,
    "White space": 0.15,
    "Portfolio fit": 0.10,
}
# Other weightings, used only to show how much the shortlist depends on the weights.
SENSITIVITY_WEIGHTS = {
    "Equal weights": {
        "Commercial": 0.20,
        "Timing": 0.20,
        "Consumer relevance": 0.20,
        "White space": 0.20,
        "Portfolio fit": 0.20,
    },
    "Commercial first": {
        "Commercial": 0.40,
        "Timing": 0.15,
        "Consumer relevance": 0.15,
        "White space": 0.15,
        "Portfolio fit": 0.15,
    },
    "Consumer first": {
        "Commercial": 0.15,
        "Timing": 0.15,
        "Consumer relevance": 0.40,
        "White space": 0.15,
        "Portfolio fit": 0.15,
    },
}
# A figure that is known for some topics only is an adjustment, not a base part: it moves the
# dimension score up or down by at most this many points; unknown means no effect ("empty is not zero").
ADJUSTMENT_POINTS = 15

# Consumer relevance = stakes + need signals; reach (how many people or decisions) is an adjustment.
# Reach is a percentile among all indicator values with the same role.
REACH_ROLES = ("affected_people", "annual_decisions")
STAKES = {"yes": 1.0, "partial": 0.6, "no": 0.3}  # taxonomy.ymyl_default: how consequential the decision is
NEED_SIGNAL_TYPES = {
    "consumer_need",
    "cost_pressure",
    "trust_and_quality_issue",
    "healthcare_access",
    "financial_risk",
    "supply_shortage",
}
NEED_SIGNALS_FOR_FULL = 3
RELEVANCE_PARTS = {"stakes": 0.5, "need": 0.5}

# Timing = regulatory momentum (events, newer counts more); movement of the market figures is an adjustment.
EVENT_HALF_LIFE_MONTHS = 12  # an event 12 months away counts half
UPCOMING_MONTHS = 24  # upcoming events further away do not count
EVENT_TYPE_WEIGHT = {
    "law_in_force": 1.0,
    "law_adopted": 0.8,
    "funding_change": 0.8,
    "court_ruling": 0.8,
    "deadline": 0.7,
    "eu_directive": 0.6,
    "policy_programme": 0.4,
}
# momentum is a percentile among the momentum of all topics; movement among all time-series steps

# White space = how little quality guidance consumers get today
WHITE_SPACE_UNKNOWN = 50  # no competitor record: not proof of a gap
WHITE_SPACE_STRONG_PENALTY = 0.5  # one strong competitor (national, assesses quality, public method)
WHITE_SPACE_QUALITY_PENALTY = 0.3  # times the share of consumer-facing competitors that assess quality

# Portfolio fit = adjacent FACTS products.
PORTFOLIO_PARTS = {"same_topic": 0.6, "same_domain": 0.4}
PORTFOLIO_SAME_TOPIC_FOR_FULL = 2
PORTFOLIO_SAME_DOMAIN_FOR_FULL = 3

# Commercial = how many organisations could be rated, can they be listed, do providers already pay
# size is a percentile among all entity counts in entity_populations
SEARCH_FOUND_POPULATION_FACTOR = 0.5  # a count that only search found (often a broad superset) counts half
LISTABILITY = {
    "public_register": 1.0,
    "chamber_directory": 0.9,
    "association_member_list": 0.7,
    "commercial_database": 0.6,
    "fragmented": 0.3,
    "none_known": 0.1,
}
COMMERCIAL_PARTS = {"size": 0.5, "listable": 0.3, "paying": 0.2}

# Evidence factor: multiplies the total. Thin or unverified evidence lowers it.
EVIDENCE_FACTOR_MIN = 0.6
PUBLISHERS_FOR_FULL = 13
EVIDENCE_PARTS = {"publishers": 0.4, "page_reviewed": 0.3, "corroborated": 0.3}
SEARCH_SHARE_LIMIT = 0.5  # above this share of search-found records ...
SEARCH_PENALTY = 0.1  # ... the factor loses this much

# Validate Next: passed all gates, then a place in the shortlist (best total first).
SHORTLIST_SIZE = 5
ONE_PER_TOPIC = True
