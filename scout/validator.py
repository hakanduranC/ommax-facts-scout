"""Deterministic check of an opportunity card. No LLM is used here.

The challenge rule: every fact and why-now claim cites existing record IDs; an invented ID or an
invented number disqualifies the card. So this module checks, for one card:

1. every cited ID exists in the `records` table and belongs to this candidate's evidence
   (`allowed_ids`); source IDs (SRC...) are not allowed as citations;
2. every fact-like statement cites at least one ID;
3. every number and date in a statement can be found in a record that the statement cites
   (same value, or the record value rounded to the precision shown);
4. a fact or why-now claim does not rest only on unverified signals;
5. a statistic keeps its period: if a cited signal, indicator or population has a period,
   the statement must name a year or a date.

Run the self-checks:  python -m unittest
"""

import re

from .db import rows

# table -> primary key column
KEYS = {
    "signals": "signal_id",
    "indicators": "indicator_id",
    "populations": "population_id",
    "competitors": "competitor_id",
    "events": "event_id",
    "learnings": "learning_id",
    "portfolio": "project_id",
    "sources": "source_id",
    "spaces": "context_id",
}
ONE_FIELDS = ("target_entity", "portfolio_fit", "competitive_situation")  # one cited statement each
FACT_LISTS = ("why_now", "facts", "historical_learning")  # lists of cited statements
SOFT_LISTS = ("hypotheses", "risks")  # IDs optional
PLAIN_FIELDS = ("title", "consumer_problem", "target_user")  # text without IDs
NEEDS_VERIFIED = ("facts", "why_now")
# If the evidence has no record of this kind, the statement may stay without an ID.
NATURAL_PREFIX = {"target_entity": "P", "portfolio_fit": "F", "competitive_situation": "C"}

ID_RE = re.compile(r"\b(?:SRC|GS|[FLSCIPRM])\d{2,5}\b")
NUMBER_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?!\d)")
GERMAN_THOUSANDS_RE = re.compile(r"(?<![\d.,])\d{1,3}(?:\.\d{3})+(?![\d])")
SCALE_RE = re.compile(
    r"\s*-?\s*(million|billion|thousand|mio|mrd|tsd|mn|bn|m|k)\.?(?![a-z])", re.IGNORECASE
)
SCALES = {
    "million": 1e6,
    "mio": 1e6,
    "mn": 1e6,
    "m": 1e6,
    "billion": 1e9,
    "mrd": 1e9,
    "bn": 1e9,
    "thousand": 1e3,
    "tsd": 1e3,
    "k": 1e3,
}
UNIT_RE = re.compile(r"\s*(%|percent|per cent|percentage|eur|€|euro)", re.IGNORECASE)
CURRENCY_BEFORE_RE = re.compile(r"(eur|€|euros?)\s*$", re.IGNORECASE)
ORDINAL_RE = re.compile(r"(st|nd|rd|th)\b", re.IGNORECASE)
# A small whole number in front of one of these words counts records ("3 competitors"); it is not a statistic.
COUNT_NOUN_RE = re.compile(
    r"^(?:\s+[\w-]+){0,3}?\s+(competitors?|offers?|records?|signals?|sources?|publishers?|events?|precedents?|"
    r"learnings?|products?|lists?|rankings?|seals?|portals?|platforms?|registers?|directories|directory|"
    r"awards?|cases?|rulings?|indicators?|gates?)\b",
    re.IGNORECASE,
)
SMALL_COUNT_MAX = 12
MAX_ROUNDING_ERROR = 0.05  # a rounded number may differ from the record by at most 5 %

MONTHS = {
    name: i + 1
    for i, name in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    )
}
MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DATE_PATTERNS = [  # (pattern, order of the groups as year/month/day)
    (re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)"), "ymd"),
    (re.compile(r"(?<!\d)(\d{4})-(\d{2})(?![\d-])"), "ym"),
    (
        re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\.?\s+(?:of\s+)?{MONTH},?\s+(\d{{4}})\b", re.IGNORECASE),
        "dmy",
    ),
    (re.compile(rf"\b{MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?,\s*(\d{{4}})\b", re.IGNORECASE), "mdy"),
    (re.compile(rf"\b{MONTH}\s+(\d{{4}})\b", re.IGNORECASE), "my"),
    (re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b"), "dmy"),
]


# ------------------------------------------------------------------ records


def fetch_record(con, record_id):
    """(table, row) of a record ID, or None if the ID does not exist."""
    hit = rows(con, "SELECT tbl FROM records WHERE id = ?", record_id)
    if not hit or hit[0]["tbl"] not in KEYS:
        return None
    table = hit[0]["tbl"]
    row = rows(con, f'SELECT * FROM "{table}" WHERE "{KEYS[table]}" = ?', record_id)
    return (table, row[0]) if row else None


def record_text(row):
    """All text of a record in lower case, without the ID and URL columns."""
    parts = [
        str(v)
        for k, v in row.items()
        if v not in (None, "") and not k.endswith(("_id", "_ids")) and k != "url"
    ]
    return " | ".join(parts).lower()


def unit_scale(unit):
    unit = (unit or "").lower()
    if re.search(r"(_bn\b|billion)", unit):
        return 1e9
    if re.search(r"(_mn?\b|million)", unit):
        return 1e6
    if "thousand" in unit:
        return 1e3
    return 1.0


def text_numbers(text):
    """Every number in a text, as plain values (5.69 m -> 5.69 and 5690000)."""
    values = set()
    for match in NUMBER_RE.finditer(text):
        value = float(match.group(1).replace(",", "") + (match.group(2) or ""))
        values.add(value)
        scale = SCALE_RE.match(text, match.end())
        if scale:
            values.add(value * SCALES[scale.group(1).lower()])
    for match in GERMAN_THOUSANDS_RE.finditer(text):  # 1.038.126 or 48.000
        values.add(float(match.group(0).replace(".", "")))
    return values


def measured_numbers(table, row):
    """The statistic of a record that belongs to its period: indicator value, population count, signal summary."""
    values = set()
    if table == "signals":
        return text_numbers((row.get("summary") or "").lower())
    for column, unit in (("value", row.get("unit")), ("count", None)):
        if table in ("indicators", "populations") and row.get(column) not in (None, ""):
            try:
                value = abs(float(row[column]))
            except ValueError:
                continue
            values.update({value, value * unit_scale(unit)})
    return values


def record_numbers(table, row):
    """Every number a record states, in its text or in its value or count field."""
    return text_numbers(record_text(row)) | (measured_numbers(table, row) if table != "signals" else set())


# ------------------------------------------------------- numbers in a statement


def find_dates(text):
    """Dates in a statement: list of (shown text, year, month, day or None), and the text without them."""
    found, rest = [], text
    for pattern, order in DATE_PATTERNS:
        for match in pattern.finditer(rest):
            parts = dict(zip(order, match.groups()))
            month = MONTHS.get(parts["m"][:3].lower()) if not parts["m"].isdigit() else int(parts["m"])
            day = int(parts["d"]) if "d" in parts else None
            if not month or not 1 <= month <= 12 or (day is not None and not 1 <= day <= 31):
                continue
            found.append((match.group(0), int(parts["y"]), month, day))
            rest = rest[: match.start()] + " " * len(match.group(0)) + rest[match.end() :]
    return found, rest


def date_in_text(year, month, day, haystack):
    name = next(n for n, i in MONTHS.items() if i == month)
    if day is None:  # month and year: also fine if the record names the month and the year apart
        return (
            f"{year}-{month:02d}" in haystack
            or re.search(rf"\b{name}[a-z]*\.?,? {year}", haystack) is not None
            or re.search(rf"(?<!\d)\d{{1,2}}\.0?{month}\.{year}", haystack) is not None
            or (re.search(rf"\b{name}", haystack) is not None and literal_in(str(year), haystack))
        )
    return (
        f"{year}-{month:02d}-{day:02d}" in haystack
        or re.search(rf"(?<!\d)0?{day}(?:st|nd|rd|th)?\.? (?:of )?{name}[a-z]*\.?,? {year}", haystack)
        is not None
        or re.search(rf"\b{name}[a-z]*\.? 0?{day}(?:st|nd|rd|th)?,? {year}", haystack) is not None
        or re.search(rf"(?<!\d)0?{day}\.0?{month}\.{year}", haystack) is not None
    )


def literal_in(token, haystack):
    """The token as written stands in the record text (not as a part of a longer number or word)."""
    return re.search(rf"(?<![a-z\d]){re.escape(token.lower())}(?![a-z\d]|[.,]\d)", haystack) is not None


def number_matches(mantissa, decimals, scale, values):
    """True if a record value equals the number, or gives it when rounded to the precision shown."""
    target = mantissa * scale
    if decimals:
        step = scale * 10**-decimals
    elif scale > 1:
        step = scale
    else:
        digits = str(int(mantissa))
        zeros = len(digits) - len(digits.rstrip("0")) if mantissa >= 100 else 0
        step = 10**zeros
    for value in values:
        gap = abs(value - target)
        if gap <= 1e-9 * max(1.0, abs(target)):
            return True
        if gap <= step / 2 + 1e-9 and gap <= MAX_ROUNDING_ERROR * abs(target):
            return True
    return False


def untraceable_numbers(text, haystack, values):
    """Check every number and date of a statement against the cited records.

    Returns (how many were checked, the ones that were not found, the statistics as
    (number, decimals, scale), whether the statement names a year or a date).
    """
    clean = ID_RE.sub(" ", text)
    dates, clean = find_dates(clean)
    checked, missing, statistics, has_period = 0, [], [], bool(dates)
    for shown, year, month, day in dates:
        checked += 1
        if not date_in_text(year, month, day, haystack):
            missing.append(shown)
    for match in NUMBER_RE.finditer(clean):
        raw = match.group(0)
        before, after = clean[: match.start()], clean[match.end() :]
        if ORDINAL_RE.match(after):  # 1st, 2nd: not a statistic
            continue
        mantissa = float(match.group(1).replace(",", "") + (match.group(2) or ""))
        decimals = len(match.group(2)) - 1 if match.group(2) else 0
        scale_match = SCALE_RE.match(after)
        scale = SCALES[scale_match.group(1).lower()] if scale_match else 1.0
        has_unit = bool(scale_match or UNIT_RE.match(after) or CURRENCY_BEFORE_RE.search(before))
        if (
            not has_unit
            and not decimals
            and "," not in raw
            and mantissa <= SMALL_COUNT_MAX
            and COUNT_NOUN_RE.match(after)
        ):
            continue  # "3 competitors": a count of records
        checked += 1
        # a name like NIS2, 455-B or § 45a: the whole token must stand in a record
        word = re.search(r"[A-Za-z]+$", before)
        tail = re.match(r"[A-Za-z]+", after)
        token = (word.group(0) if word else "") + raw + (tail.group(0) if tail else "")
        if token != raw and literal_in(token, haystack):
            continue
        is_year = (
            not has_unit and not decimals and "," not in raw and len(raw) == 4 and 1900 <= mantissa <= 2100
        )
        if is_year:  # a year must stand in the record as written
            has_period = True
            if not literal_in(raw, haystack):
                missing.append(raw)
            continue
        statistics.append((mantissa, decimals, scale))
        if not scale_match and literal_in(raw, haystack):
            continue
        if not number_matches(mantissa, decimals, scale, values):
            missing.append(raw + (scale_match.group(0) if scale_match else ""))
    return checked, missing, statistics, has_period


# --------------------------------------------------------------------- card


def statements(card):
    """Every statement of a card: (field, index or None, text, ids, kind)."""
    for field in PLAIN_FIELDS:
        yield field, None, card.get(field) or "", [], "plain"
    for field in ONE_FIELDS:
        item = card.get(field) or {}
        yield field, None, item.get("text") or "", item.get("ids") or [], "fact"
    for field in FACT_LISTS:
        for i, item in enumerate(card.get(field) or []):
            yield field, i, item.get("text") or "", item.get("ids") or [], "fact"
    for field in SOFT_LISTS:
        for i, item in enumerate(card.get(field) or []):
            yield field, i, item.get("text") or "", item.get("ids") or [], "soft"
    for i, question in enumerate(card.get("next_validation_questions") or []):
        yield "next_validation_questions", i, question or "", [], "plain"


def validate_card(con, card, allowed_ids):
    """Check one card. `allowed_ids` = the kept evidence records of this candidate.

    Returns {"passed", "checked_ids", "checked_numbers", "problems"} and, as an extra key,
    "details": one {"field", "index", "text", "problem"} per problem, so the caller can
    remove the statement.
    """
    allowed_ids = set(allowed_ids)
    cache = {}

    def record(record_id):
        if record_id not in cache:
            found = fetch_record(con, record_id)
            cache[record_id] = (
                None
                if found is None
                else {
                    "table": found[0],
                    "row": found[1],
                    "text": record_text(found[1]),
                    "numbers": record_numbers(*found),
                }
            )
        return cache[record_id]

    details, seen_ids, checked_numbers = [], set(), 0

    def problem(field, index, text, message):
        details.append({"field": field, "index": index, "text": text, "problem": message})

    for field, index, text, ids, kind in statements(card):
        cited = list(dict.fromkeys(list(ids) + ID_RE.findall(text)))
        seen_ids.update(cited)
        valid = []
        for record_id in cited:  # check 1
            if record_id.startswith("SRC"):
                problem(field, index, text, f"{record_id}: a source ID is not allowed as a citation")
            elif record(record_id) is None:
                problem(field, index, text, f"{record_id}: invented ID, no such record in the dataset")
            elif record_id not in allowed_ids:
                problem(
                    field,
                    index,
                    text,
                    f"{record_id}: cites a record that is not in this candidate's evidence",
                )
            else:
                valid.append(record_id)

        if kind == "fact" and not ids:  # check 2
            prefix = NATURAL_PREFIX.get(field)
            no_such_evidence = prefix and not any(i.startswith(prefix) for i in allowed_ids)
            if not (no_such_evidence and not re.search(r"\d", text)):
                problem(field, index, text, "no record ID cited")
        if field == "historical_learning" and not any(i.startswith("L") for i in valid):
            problem(field, index, text, "a historical learning must cite a learning record (L...)")

        # check 3: with IDs, a number must be in a cited record; without IDs (title, question,
        # hypothesis without IDs) it must at least be in one record of the evidence
        pool = valid if (kind == "fact" or valid) else sorted(allowed_ids)
        pool_records = [record(i) for i in pool if record(i) is not None]
        haystack = "\n".join(r["text"] for r in pool_records)
        values = set().union(*(r["numbers"] for r in pool_records)) if pool_records else set()
        checked, missing, statistics, has_period = untraceable_numbers(text, haystack, values)
        checked_numbers += checked
        where = f"the cited records {valid}" if (kind == "fact" or valid) else "any record of the evidence"
        for number in missing:
            problem(field, index, text, f'number "{number}" is not found in {where}')

        if kind == "fact" and statistics and not has_period:  # check 5
            # only for a number that is the dated statistic of a cited record (not "53 chambers" in a name)
            periods = [
                f"{i}: {record(i)['row']['period']}"
                for i in valid
                if re.search(r"(19|20)\d\d", record(i)["row"].get("period") or "")
                and any(
                    number_matches(*number, measured_numbers(record(i)["table"], record(i)["row"]))
                    for number in statistics
                )
            ]
            if periods:
                problem(
                    field,
                    index,
                    text,
                    "a number is given without its period; the cited records say " + "; ".join(periods),
                )

        if field in NEEDS_VERIFIED and valid:  # check 4
            tables = [record(i) for i in valid]
            if all(
                r["table"] == "signals" and r["row"].get("evidence_status") != "source_backed_summary"
                for r in tables
            ):
                problem(
                    field,
                    index,
                    text,
                    "unverified signal used as a fact "
                    f"({', '.join(valid)} is curated_unverified or derived_hypothesis)",
                )

    problems = []
    for d in details:
        place = d["field"] if d["index"] is None else f"{d['field']}[{d['index']}]"
        problems.append(f'{place}: {d["problem"]} — "{d["text"][:160]}"')
    return {
        "passed": not problems,
        "checked_ids": len(seen_ids),
        "checked_numbers": checked_numbers,
        "problems": problems,
        "details": details,
    }
