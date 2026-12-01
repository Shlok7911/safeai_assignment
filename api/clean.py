"""Turn the raw usage export into numbers a morning briefing can trust.

The source file is close to one row per service per day, with a handful of
rows that would distort a total if they were summed as-is. Cleaning is
deliberate and reported back to the caller; nothing is dropped quietly.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

# The eight services in the export. Anything else is a data problem, not a
# ninth product.
CANONICAL_SERVICES = (
    "auth-api",
    "ledger",
    "media-resize",
    "notifications",
    "payments-api",
    "reports",
    "search",
    "web-gateway",
)

# A service has to move by at least this much before the page calls it out.
# 0.25 percentage points is enough to clear day-to-day noise in this file
# and small enough that search's late-month climb still clears it easily.
ERROR_RATE_RISE = 0.0025
MIN_REQUESTS = 1_000
P95_RISE_RATIO = 0.25
P95_RISE_MS = 50
VOLUME_STEADY = 0.10

WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


@dataclass(frozen=True)
class UsageRow:
    date: date
    service: str
    region: str
    requests: int
    errors: int
    p95_ms: float | None
    cost_usd: float | None


@dataclass
class CleanResult:
    rows: list[UsageRow]
    notes: list[str]
    source_rows: int


@dataclass
class Metrics:
    requests: int
    errors: int
    error_rate: float | None
    p95_ms: float | None
    cost_usd: float | None
    empty: bool = False


def load_usage(path: Path) -> CleanResult:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("Usage file must be a JSON array")
    return clean_records(raw)


def clean_records(raw: list[dict]) -> CleanResult:
    notes: list[str] = []
    unique = _drop_exact_duplicates(raw, notes)
    relabeled = _relabel_odd_names(unique, notes)
    rows, skipped = _parse_rows(relabeled, notes)
    _note_collisions(rows, notes)
    rows.sort(key=lambda row: (row.date, row.service))
    if skipped:
        notes.append(f"Skipped {skipped} row{'s' if skipped != 1 else ''} that could not be parsed.")
    return CleanResult(rows=rows, notes=notes, source_rows=len(raw))


def weighted_p95(rows: list[UsageRow]) -> float | None:
    """Average of daily p95 values, weighted by requests.

    Days with no p95 are left out of both the total and the weight. Filling
    them in as 0 ms would make a missing measurement look instant.
    """

    total = 0.0
    weight = 0
    for row in rows:
        if row.p95_ms is None or row.requests <= 0:
            continue
        total += row.p95_ms * row.requests
        weight += row.requests
    if weight == 0:
        return None
    return total / weight


def build_briefing(
    rows: list[UsageRow],
    *,
    service: str | None = None,
    start: date | None = None,
    end: date | None = None,
    query: str | None = None,
    notes: list[str] | None = None,
    source_rows: int | None = None,
) -> dict:
    if start and end and start > end:
        raise ValueError("start is after end")

    known = sorted({row.service for row in rows})
    scoped = [
        row
        for row in rows
        if (service is None or row.service == service)
        and (start is None or row.date >= start)
        and (end is None or row.date <= end)
    ]
    dates = sorted({row.date for row in scoped})
    recent_dates, prior_dates = _comparison_windows(dates)
    recent_set = set(recent_dates)
    prior_set = set(prior_dates)
    recent_rows = [row for row in scoped if row.date in recent_set]
    prior_rows = [row for row in scoped if row.date in prior_set]

    recent_by = _group_by_service(recent_rows)
    prior_by = _group_by_service(prior_rows)
    subjects = _service_moves(recent_by, prior_by)
    callout = _pick_callout(subjects) if service is None else _pick_callout(
        [item for item in subjects if item["service"] == service]
    )

    if service:
        subject_name = service
        subject_kind = "selected"
    elif callout is not None:
        subject_name = callout["service"]
        subject_kind = "callout"
    else:
        subject_name = None
        subject_kind = "fleet"

    if subject_name is None:
        recent_metrics = _summarize(recent_rows)
        prior_metrics = _summarize(prior_rows)
    else:
        recent_metrics = _summarize(recent_by.get(subject_name, []))
        prior_metrics = _summarize(prior_by.get(subject_name, []))

    fleet_recent = _summarize(recent_rows) if service is None else None
    fleet_prior = _summarize(prior_rows) if service is None else None

    kpis = _kpis(
        recent_metrics,
        prior_metrics,
        subject_name=subject_name,
        subject_kind=subject_kind,
        subjects=subjects,
    )
    title, dek, headline_tone = _headline(
        callout,
        service,
        comparable=bool(prior_dates),
    )
    context, context_share = _context(callout, service, subjects, fleet_recent, fleet_prior)

    table_mode = "days" if service else "services"
    if table_mode == "days":
        table = _day_table(recent_rows)
    else:
        table = _service_table(recent_by, prior_by)
        needle = (query or "").casefold().strip()
        if needle:
            table = [item for item in table if needle in item["service"].casefold()]

    series_rows = scoped
    series = _series(series_rows, recent_set)
    return {
        "title": title,
        "dek": dek,
        "headline_tone": headline_tone,
        "header_note": _header_note(recent_dates, prior_dates),
        "comparison": {
            "recent_start": _iso(recent_dates[0]) if recent_dates else None,
            "recent_end": _iso(recent_dates[-1]) if recent_dates else None,
            "prior_start": _iso(prior_dates[0]) if prior_dates else None,
            "prior_end": _iso(prior_dates[-1]) if prior_dates else None,
            "recent_days": len(recent_dates),
            "prior_days": len(prior_dates),
            "same_weekdays": bool(
                recent_dates
                and prior_dates
                and len(recent_dates) == len(prior_dates)
                and recent_dates[0].weekday() == prior_dates[0].weekday()
            ),
            "start_weekday": _weekday(recent_dates[0]) if recent_dates else None,
        },
        "kpis": kpis,
        "kpi_scope": _kpi_scope(subject_name, subject_kind),
        "callout": callout,
        "context": context,
        "context_share": context_share,
        "table_mode": table_mode,
        "table": table,
        "series": series,
        "series_label": (
            f"{service} error rate by day" if service else "All services, error rate by day"
        ),
        "services": known,
        "data_start": _iso(min(row.date for row in rows)) if rows else None,
        "data_end": _iso(max(row.date for row in rows)) if rows else None,
        "notes": list(notes or []),
        "source_rows": source_rows if source_rows is not None else len(rows),
        "rows": len(rows),
    }


def fmt_rate(value: float | None) -> str:
    if value is None:
        return "\u2014"
    return f"{value * 100:.2f}%"


def fmt_pp(delta: float | None) -> str:
    if delta is None:
        return "\u2014"
    points = delta * 100
    if abs(points) < 0.005:
        return "0.00 pp"
    return f"{points:+.2f} pp"


def fmt_ms(value: float | None) -> str:
    if value is None:
        return "\u2014"
    return f"{value:,.0f} ms"


def fmt_cost(value: float | None) -> str:
    if value is None:
        return "\u2014"
    return f"${value:,.2f}"


def fmt_int(value: int | None) -> str:
    if value is None:
        return "\u2014"
    return f"{value:,}"


def fmt_pct_change(recent: float | None, prior: float | None) -> str:
    if recent is None or prior is None or prior == 0:
        return "\u2014"
    change = (recent - prior) / prior * 100
    if abs(change) < 0.05:
        return "0.0%"
    return f"{change:+.1f}%"


def _drop_exact_duplicates(raw: list[dict], notes: list[str]) -> list[dict]:
    seen: set[tuple] = set()
    kept: list[dict] = []
    dropped: list[str] = []
    for record in raw:
        key = (
            record.get("date"),
            record.get("service"),
            record.get("region"),
            record.get("requests"),
            record.get("errors"),
            record.get("p95_ms"),
            record.get("cost_usd"),
        )
        if key in seen:
            dropped.append(f"{record.get('service')} on {record.get('date')}")
            continue
        seen.add(key)
        kept.append(record)
    if dropped:
        listed = ", ".join(dropped)
        notes.append(
            f"Dropped {len(dropped)} exact duplicate row{'s' if len(dropped) != 1 else ''} ({listed}) so that day is not counted twice."
        )
    return kept


def _relabel_odd_names(records: list[dict], notes: list[str]) -> list[dict]:
    """Fix service names that are not one of the eight.

    A pure capitalization difference ("Search" on a day with no "search") is
    renamed. A name that casefolds onto a service already present that day is
    only moved when exactly one canonical service is missing, which is the
    shape of the 19 Oct row: "Payments-API" sits beside a real payments-api
    row, and web-gateway is the only service with no row.
    """

    by_date: dict[str, list[dict]] = {}
    for record in records:
        by_date.setdefault(str(record.get("date")), []).append(record)

    canonical = set(CANONICAL_SERVICES)
    for day, group in by_date.items():
        present = {record.get("service") for record in group}
        missing = [name for name in CANONICAL_SERVICES if name not in present]
        for record in group:
            name = record.get("service")
            if not isinstance(name, str) or name in canonical:
                continue
            folded = name.casefold()
            if folded in present and len(missing) == 1:
                target = missing[0]
                record["service"] = target
                notes.append(
                    f'Renamed "{name}" on {day} to {target}. '
                    f"{folded} already had a row that day, and {target} was the only missing service."
                )
            elif folded in canonical and folded not in present:
                record["service"] = folded
                notes.append(f'Normalized "{name}" on {day} to {folded}.')
            else:
                notes.append(
                    f'Left "{name}" on {day} unchanged. It is not one of the eight services, '
                    "and more than one service was missing that day, so it was not reassigned."
                )
    return records


def _parse_rows(records: list[dict], notes: list[str]) -> tuple[list[UsageRow], int]:
    rows: list[UsageRow] = []
    skipped = 0
    missing_p95: list[str] = []
    negative_costs: list[str] = []
    for record in records:
        try:
            parsed, p95_missing, negative = _parse_row(record)
        except ValueError:
            skipped += 1
            continue
        rows.append(parsed)
        if p95_missing:
            missing_p95.append(f"{parsed.service} on {parsed.date.isoformat()}")
        if negative is not None:
            negative_costs.append(
                f"{parsed.service} on {parsed.date.isoformat()} reported {negative:g} USD"
            )
    if missing_p95:
        listed = ", ".join(missing_p95)
        notes.append(
            f"Skipped {len(missing_p95)} missing p95 value{'s' if len(missing_p95) != 1 else ''} "
            f"when averaging latency ({listed}). They are not treated as 0 ms."
        )
    if negative_costs:
        listed = "; ".join(negative_costs)
        notes.append(
            f"Excluded {len(negative_costs)} negative cost{'s' if len(negative_costs) != 1 else ''} "
            f"from spend ({listed}). Requests and errors on those rows still count."
        )
    return rows, skipped


def _parse_row(record: dict) -> tuple[UsageRow, bool, float | None]:
    try:
        parsed_date = datetime.strptime(str(record["date"]), "%Y-%m-%d").date()
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("date") from exc
    service = record.get("service")
    region = record.get("region")
    if not isinstance(service, str) or not service.strip():
        raise ValueError("service")
    if not isinstance(region, str) or not region.strip():
        raise ValueError("region")
    requests = _as_int(record.get("requests"), "requests")
    errors = _as_int(record.get("errors"), "errors")
    if requests < 0 or errors < 0 or errors > requests:
        raise ValueError("counts")
    p95_missing = record.get("p95_ms") is None
    p95 = None if p95_missing else _as_float(record.get("p95_ms"), "p95_ms")
    if p95 is not None and p95 < 0:
        raise ValueError("p95_ms")
    raw_cost = record.get("cost_usd")
    negative: float | None = None
    cost: float | None
    if raw_cost is None:
        cost = None
    else:
        cost = _as_float(raw_cost, "cost_usd")
        if cost < 0:
            negative = cost
            cost = None
    row = UsageRow(
        date=parsed_date,
        service=service.strip(),
        region=region.strip(),
        requests=requests,
        errors=errors,
        p95_ms=p95,
        cost_usd=cost,
    )
    return row, p95_missing, negative


def _as_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(field)
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(field)
    return int(value)


def _as_float(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(field)
    return float(value)


def _note_collisions(rows: list[UsageRow], notes: list[str]) -> None:
    counts: dict[tuple[date, str], int] = {}
    for row in rows:
        key = (row.date, row.service)
        counts[key] = counts.get(key, 0) + 1
    for (day, service), count in sorted(counts.items()):
        if count > 1:
            notes.append(
                f"Kept {count} different rows for {service} on {day.isoformat()}. "
                "They are not exact copies, so both still count."
            )


def _comparison_windows(dates: list[date]) -> tuple[list[date], list[date]]:
    if len(dates) >= 14:
        return dates[-7:], dates[-14:-7]
    if len(dates) >= 2:
        cut = len(dates) // 2
        return dates[cut:], dates[:cut]
    return dates, []


def _group_by_service(rows: list[UsageRow]) -> dict[str, list[UsageRow]]:
    grouped: dict[str, list[UsageRow]] = {}
    for row in rows:
        grouped.setdefault(row.service, []).append(row)
    return grouped


def _summarize(rows: list[UsageRow]) -> Metrics:
    if not rows:
        return Metrics(0, 0, None, None, None, empty=True)
    requests = sum(row.requests for row in rows)
    errors = sum(row.errors for row in rows)
    rate = (errors / requests) if requests else None
    cost = sum(row.cost_usd for row in rows if row.cost_usd is not None)
    return Metrics(requests, errors, rate, weighted_p95(rows), cost)


def _service_moves(
    recent_by: dict[str, list[UsageRow]],
    prior_by: dict[str, list[UsageRow]],
) -> list[dict]:
    moves = []
    for service in sorted(set(recent_by) | set(prior_by)):
        recent = _summarize(recent_by.get(service, []))
        prior = _summarize(prior_by.get(service, []))
        rate_delta = _subtract(recent.error_rate, prior.error_rate)
        p95_delta = _subtract(recent.p95_ms, prior.p95_ms)
        moves.append(
            {
                "service": service,
                "region": _region(recent_by.get(service, []) + prior_by.get(service, [])),
                "recent": recent,
                "prior": prior,
                "error_rate_delta": rate_delta,
                "p95_delta": p95_delta,
            }
        )
    return moves


def _pick_callout(subjects: list[dict]) -> dict | None:
    eligible = [
        item
        for item in subjects
        if item["recent"].requests >= MIN_REQUESTS
        and item["prior"].requests >= MIN_REQUESTS
        and item["error_rate_delta"] is not None
        and item["error_rate_delta"] >= ERROR_RATE_RISE
    ]
    if eligible:
        top = max(eligible, key=lambda item: item["error_rate_delta"])
        others = [
            item["service"]
            for item in eligible
            if item["service"] != top["service"]
        ]
        return _callout_payload(top, others, kind="error_rate")

    latency = []
    for item in subjects:
        prior_p95 = item["prior"].p95_ms
        delta = item["p95_delta"]
        if (
            item["recent"].requests < MIN_REQUESTS
            or item["prior"].requests < MIN_REQUESTS
            or prior_p95 is None
            or prior_p95 <= 0
            or delta is None
        ):
            continue
        if delta >= P95_RISE_MS and delta / prior_p95 >= P95_RISE_RATIO:
            latency.append(item)
    if not latency:
        return None
    top = max(latency, key=lambda item: item["p95_delta"])
    return _callout_payload(top, [], kind="latency")


def _callout_payload(top: dict, others: list[str], *, kind: str) -> dict:
    recent: Metrics = top["recent"]
    prior: Metrics = top["prior"]
    return {
        "service": top["service"],
        "kind": kind,
        "error_rate_recent": recent.error_rate,
        "error_rate_prior": prior.error_rate,
        "error_rate_delta": top["error_rate_delta"],
        "p95_recent": recent.p95_ms,
        "p95_prior": prior.p95_ms,
        "p95_delta": top["p95_delta"],
        "requests_recent": recent.requests,
        "requests_prior": prior.requests,
        "also": others,
    }


def _headline(
    callout: dict | None,
    selected: str | None,
    *,
    comparable: bool,
) -> tuple[str, str, str]:
    if not comparable:
        if selected:
            return (
                f"{selected}, this window",
                "There aren't earlier days in the range, so these are levels, not a change.",
                "calm",
            )
        return (
            "No earlier window to compare",
            "The range needs two stretches of days before the page can say whether anything got worse.",
            "calm",
        )
    if callout is None:
        if selected:
            return (
                f"{selected} is steady",
                "Error rate and latency are within the noise of the previous window.",
                "calm",
            )
        return (
            "No service is clearly getting worse",
            "No service's error rate rose by 0.25 percentage points or more against the previous window.",
            "calm",
        )

    service = callout["service"]
    if callout["kind"] == "latency":
        title = f"{service} is getting slower"
        dek = (
            f"Typical p95 went from {fmt_ms(callout['p95_prior'])} to {fmt_ms(callout['p95_recent'])}. "
            "Error rate did not move with it."
        )
        return title, dek, "worse"

    title = f"{service} is getting worse"
    parts = [
        f"Error rate went from {fmt_rate(callout['error_rate_prior'])} to {fmt_rate(callout['error_rate_recent'])}."
    ]
    if (
        callout["p95_prior"] is not None
        and callout["p95_recent"] is not None
        and callout["p95_delta"] is not None
        and callout["p95_delta"] > 0
    ):
        parts.append(
            f"Typical p95 went from {fmt_ms(callout['p95_prior'])} to {fmt_ms(callout['p95_recent'])}."
        )
    if callout["also"]:
        listed = ", ".join(callout["also"])
        parts.append(f"Also up, by less: {listed}.")
    return title, " ".join(parts), "worse"


def _context(
    callout: dict | None,
    selected: str | None,
    subjects: list[dict],
    fleet_recent: Metrics | None,
    fleet_prior: Metrics | None,
) -> tuple[str | None, float | None]:
    if selected or callout is None or fleet_recent is None or fleet_prior is None:
        return None, None
    if callout["kind"] != "error_rate":
        return None, None
    sentence = (
        f"Across all services, error rate went from {fmt_rate(fleet_prior.error_rate)} "
        f"to {fmt_rate(fleet_recent.error_rate)}."
    )
    subject = next((item for item in subjects if item["service"] == callout["service"]), None)
    if subject is None:
        return sentence, None
    service_extra = subject["recent"].errors - subject["prior"].errors
    fleet_extra = fleet_recent.errors - fleet_prior.errors
    share: float | None = None
    if service_extra > 0 and fleet_extra > 0:
        share = service_extra / fleet_extra
        if share >= 1:
            sentence += (
                f" {callout['service']} accounts for the increase in errors. "
                "Taken together, the other services had fewer errors than the week before."
            )
        elif share >= 0.5:
            sentence += (
                f" {callout['service']} accounts for {share:.0%} of the additional errors."
            )
    elif service_extra > 0 and fleet_extra <= 0:
        sentence += f" {callout['service']} accounts for the increase in errors."
        share = 1.0
    return sentence, share


def _kpis(
    recent: Metrics,
    prior: Metrics,
    *,
    subject_name: str | None,
    subject_kind: str,
    subjects: list[dict],
) -> list[dict]:
    rate_delta = _subtract(recent.error_rate, prior.error_rate)
    p95_delta = _subtract(recent.p95_ms, prior.p95_ms)
    rate_label = f"{subject_name} error rate" if subject_name else "Error rate"
    cards = [
        {
            "id": "error_rate",
            "label": rate_label,
            "display": fmt_rate(recent.error_rate),
            "comparison": _was(fmt_rate(prior.error_rate), prior.error_rate is not None),
            "delta_display": fmt_pp(rate_delta),
            "tone": _rate_tone(rate_delta),
            "detail": "Share of requests that failed",
            "raw_value": recent.error_rate,
            "prior_raw": prior.error_rate,
        },
        _latency_card(recent, prior, p95_delta, subject_name, subject_kind, subjects),
        _volume_card(recent, prior, rate_delta, subject_name),
    ]
    return cards


def _latency_card(
    recent: Metrics,
    prior: Metrics,
    p95_delta: float | None,
    subject_name: str | None,
    subject_kind: str,
    subjects: list[dict],
) -> dict:
    label = f"{subject_name} p95" if subject_name else "Typical p95"
    detail = "Request-weighted average of daily p95. Missing days are left out."
    value = recent.p95_ms
    prior_value = prior.p95_ms
    delta = p95_delta
    if subject_kind == "fleet":
        slowest = _slowest(subjects)
        if slowest is not None:
            label = f"{slowest['service']} p95"
            detail = "Highest typical p95 in the latest window. Nothing else moved enough to call out."
            value = slowest["recent"].p95_ms
            prior_value = slowest["prior"].p95_ms
            delta = slowest["p95_delta"]
    return {
        "id": "latency",
        "label": label,
        "display": fmt_ms(value),
        "comparison": _was(fmt_ms(prior_value), prior_value is not None),
        "delta_display": _ms_delta(delta),
        "tone": _p95_tone(delta, prior_value),
        "detail": detail,
        "raw_value": value,
        "prior_raw": prior_value,
    }


def _volume_card(
    recent: Metrics,
    prior: Metrics,
    rate_delta: float | None,
    subject_name: str | None,
) -> dict:
    delta_display = fmt_pct_change(recent.requests, prior.requests)
    if prior.requests <= 0:
        tone = "flat"
        detail = "No earlier window to compare."
    else:
        change = (recent.requests - prior.requests) / prior.requests
        if abs(change) < VOLUME_STEADY:
            tone = "flat"
        elif change > 0:
            tone = "up"
        else:
            tone = "down"
        detail = _volume_detail(change, rate_delta)
    return {
        "id": "requests",
        "label": f"{subject_name} requests" if subject_name else "Requests",
        "display": fmt_int(recent.requests) if recent.requests or prior.requests else "\u2014",
        "comparison": _was(fmt_int(prior.requests), not prior.empty),
        "delta_display": delta_display,
        "tone": tone,
        "detail": detail,
        "raw_value": recent.requests,
        "prior_raw": prior.requests,
    }


def _volume_detail(change: float, rate_delta: float | None) -> str:
    worsening = rate_delta is not None and rate_delta >= ERROR_RATE_RISE
    if not worsening:
        return "Request volume against the previous window."
    if abs(change) < VOLUME_STEADY:
        return "Volume is steady, so this is not a traffic spike."
    if change > 0:
        return "Volume is up too. Part of this may be load."
    return "Volume is down, so the higher rate is not from a surge."


def _slowest(subjects: list[dict]) -> dict | None:
    ranked = [item for item in subjects if item["recent"].p95_ms is not None]
    if not ranked:
        return None
    return max(ranked, key=lambda item: item["recent"].p95_ms)


def _service_table(
    recent_by: dict[str, list[UsageRow]],
    prior_by: dict[str, list[UsageRow]],
) -> list[dict]:
    table = []
    for service in sorted(set(recent_by) | set(prior_by)):
        recent = _summarize(recent_by.get(service, []))
        prior = _summarize(prior_by.get(service, []))
        delta = _subtract(recent.error_rate, prior.error_rate)
        table.append(
            {
                "service": service,
                "region": _region(recent_by.get(service, []) + prior_by.get(service, [])),
                "requests": recent.requests,
                "requests_display": fmt_int(recent.requests),
                "errors": recent.errors,
                "error_rate": recent.error_rate,
                "error_rate_display": fmt_rate(recent.error_rate),
                "error_rate_delta": delta,
                "delta_display": fmt_pp(delta),
                "delta_tone": _rate_tone(delta),
                "p95_ms": recent.p95_ms,
                "p95_display": fmt_ms(recent.p95_ms),
                "cost_usd": recent.cost_usd,
                "cost_display": fmt_cost(recent.cost_usd),
            }
        )
    return table


def _day_table(rows: list[UsageRow]) -> list[dict]:
    by_date: dict[date, list[UsageRow]] = {}
    for row in rows:
        by_date.setdefault(row.date, []).append(row)
    table = []
    for day in sorted(by_date):
        metrics = _summarize(by_date[day])
        table.append(
            {
                "date": day.isoformat(),
                "date_display": f"{_weekday(day)[:3]} {day.day} {_month(day)}",
                "requests": metrics.requests,
                "requests_display": fmt_int(metrics.requests),
                "errors": metrics.errors,
                "errors_display": fmt_int(metrics.errors),
                "error_rate": metrics.error_rate,
                "error_rate_display": fmt_rate(metrics.error_rate),
                "p95_ms": metrics.p95_ms,
                "p95_display": fmt_ms(metrics.p95_ms),
                "cost_usd": metrics.cost_usd,
                "cost_display": fmt_cost(metrics.cost_usd),
            }
        )
    return table


def _series(rows: list[UsageRow], recent: set[date]) -> list[dict]:
    by_date: dict[date, list[UsageRow]] = {}
    for row in rows:
        by_date.setdefault(row.date, []).append(row)
    points = []
    for day in sorted(by_date):
        metrics = _summarize(by_date[day])
        points.append(
            {
                "date": day.isoformat(),
                "error_rate": metrics.error_rate,
                "requests": metrics.requests,
                "in_recent": day in recent,
            }
        )
    return points


def _header_note(recent: list[date], prior: list[date]) -> str:
    if not recent:
        return "No days in this range."
    if not prior:
        return (
            f"Numbers use {_fmt_span(recent)}. "
            "There aren't earlier days in this range to compare."
        )
    note = f"Numbers use {_fmt_span(recent)} vs {_fmt_span(prior)}."
    if len(recent) == len(prior) and recent[0].weekday() == prior[0].weekday():
        note += f" Both windows start on {_weekday(recent[0])}."
    return note


def _fmt_span(dates: list[date]) -> str:
    start, end = dates[0], dates[-1]
    if start == end:
        return f"{start.day} {_month(start)}"
    if start.month == end.month and start.year == end.year:
        return f"{start.day}\u2013{end.day} {_month(start)}"
    return f"{start.day} {_month(start)}\u2013{end.day} {_month(end)}"


def _weekday(value: date) -> str:
    return WEEKDAYS[value.weekday()]


def _month(value: date) -> str:
    return MONTHS[value.month - 1]


def _kpi_scope(subject_name: str | None, subject_kind: str) -> str:
    if subject_kind == "selected" and subject_name:
        return f"These three numbers are {subject_name}."
    if subject_kind == "callout" and subject_name:
        return f"These three numbers are {subject_name}, the service that moved."
    return "These three numbers cover every service in the latest window."


def _region(rows: list[UsageRow]) -> str:
    return ", ".join(sorted({row.region for row in rows}))


def _subtract(recent: float | None, prior: float | None) -> float | None:
    if recent is None or prior is None:
        return None
    return recent - prior


def _was(formatted: str, available: bool) -> str:
    if not available:
        return "no earlier figure"
    return f"was {formatted}"


def _rate_tone(delta: float | None) -> str:
    if delta is None or abs(delta) < 0.0005:
        return "flat"
    return "worse" if delta > 0 else "better"


def _p95_tone(delta: float | None, prior: float | None) -> str:
    if delta is None or prior is None or prior <= 0:
        return "flat"
    if abs(delta) / prior < 0.05:
        return "flat"
    return "worse" if delta > 0 else "better"


def _ms_delta(delta: float | None) -> str:
    if delta is None:
        return "\u2014"
    return f"{delta:+,.0f} ms"


def _iso(value: date) -> str:
    return value.isoformat()
