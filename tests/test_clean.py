"""Tests for the rough edges in the usage export, and for the briefing."""

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.clean import (
    UsageRow,
    build_briefing,
    clean_records,
    fmt_cost,
    fmt_ms,
    fmt_pp,
    fmt_rate,
    load_usage,
    weighted_p95,
)
from api.main import app

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "service-usage.json"


def record(**overrides) -> dict:
    base = {
        "date": "2026-10-01",
        "service": "search",
        "region": "ap-southeast-1",
        "requests": 1000,
        "errors": 10,
        "p95_ms": 200,
        "cost_usd": 10.0,
    }
    base.update(overrides)
    return base


def test_formatters_round_the_way_the_page_speaks():
    assert fmt_rate(0.028) == "2.80%"
    assert fmt_pp(0.021) == "+2.10 pp"
    assert fmt_pp(-0.004) == "-0.40 pp"
    assert fmt_ms(1102.4) == "1,102 ms"
    assert fmt_ms(None) == "\u2014"
    assert fmt_cost(130.2) == "$130.20"
    assert fmt_cost(-1) == "$-1.00"


def test_exact_duplicate_is_counted_once():
    raw = [
        record(service="payments-api", date="2026-10-12", requests=92895, errors=280, cost_usd=92.04),
        record(service="payments-api", date="2026-10-12", requests=92895, errors=280, cost_usd=92.04),
    ]
    cleaned = clean_records(raw)
    assert len(cleaned.rows) == 1
    assert cleaned.rows[0].requests == 92895
    assert any("exact duplicate" in note for note in cleaned.notes)


def test_different_rows_for_the_same_day_are_kept_and_noted():
    raw = [
        record(requests=100, errors=1),
        record(requests=50, errors=2),
    ]
    cleaned = clean_records(raw)
    assert len(cleaned.rows) == 2
    assert any("not exact copies" in note for note in cleaned.notes)


def test_negative_cost_is_left_out_of_spend_but_traffic_still_counts():
    raw = [record(date="2026-10-09", requests=273809, errors=1695, cost_usd=-130.28)]
    cleaned = clean_records(raw)
    assert cleaned.rows[0].cost_usd is None
    assert cleaned.rows[0].requests == 273809
    assert cleaned.rows[0].errors == 1695
    assert any("negative cost" in note for note in cleaned.notes)

    briefing = build_briefing(cleaned.rows, service="search")
    spend_in_table = briefing["table"][0]["cost_usd"]
    assert spend_in_table == 0
    assert briefing["table"][0]["errors"] == 1695


def test_missing_p95_is_not_treated_as_zero():
    rows = [
        UsageRow(date(2026, 10, 5), "media-resize", "us-east-1", 10, 1, None, 1.0),
        UsageRow(date(2026, 10, 6), "media-resize", "us-east-1", 10, 1, 100.0, 1.0),
    ]
    assert weighted_p95(rows) == 100


def test_case_difference_is_normalized_when_the_real_name_is_absent():
    cleaned = clean_records([record(service="Search")])
    assert cleaned.rows[0].service == "search"
    assert any("Normalized" in note for note in cleaned.notes)


def test_odd_name_is_not_reassigned_when_several_services_are_missing():
    raw = [
        record(service="payments-api", requests=100, p95_ms=180),
        record(service="Payments-API", requests=500000, p95_ms=46),
    ]
    cleaned = clean_records(raw)
    names = {row.service for row in cleaned.rows}
    assert "Payments-API" in names
    assert "web-gateway" not in names
    assert any("Left" in note and "Payments-API" in note for note in cleaned.notes)


def test_real_file_repairs_the_four_rough_edges():
    cleaned = load_usage(DATA)
    assert cleaned.source_rows == 241
    assert len(cleaned.rows) == 240

    october_12 = [
        row
        for row in cleaned.rows
        if row.date == date(2026, 10, 12) and row.service == "payments-api"
    ]
    assert len(october_12) == 1
    assert october_12[0].requests == 92895

    october_19 = [row for row in cleaned.rows if row.date == date(2026, 10, 19)]
    services = {row.service for row in october_19}
    assert "Payments-API" not in services
    assert "web-gateway" in services
    payments = next(row for row in october_19 if row.service == "payments-api")
    gateway = next(row for row in october_19 if row.service == "web-gateway")
    assert payments.requests == 95398
    assert gateway.requests == 588035

    negative = [
        row
        for row in cleaned.rows
        if row.date == date(2026, 10, 9) and row.service == "search"
    ]
    assert len(negative) == 1
    assert negative[0].cost_usd is None
    assert negative[0].requests == 273809

    missing_latency = [
        (row.date, row.service) for row in cleaned.rows if row.p95_ms is None
    ]
    assert missing_latency == [
        (date(2026, 10, 5), "media-resize"),
        (date(2026, 10, 15), "auth-api"),
    ]

    joined = " ".join(cleaned.notes)
    assert "payments-api on 2026-10-12" in joined
    assert "search on 2026-10-09" in joined
    assert "media-resize on 2026-10-05" in joined
    assert "web-gateway" in joined


def test_real_briefing_points_at_search_and_keeps_weekends_fair():
    cleaned = load_usage(DATA)
    briefing = build_briefing(
        cleaned.rows,
        notes=cleaned.notes,
        source_rows=cleaned.source_rows,
    )
    assert briefing["title"] == "search is getting worse"
    assert briefing["callout"]["service"] == "search"
    assert briefing["callout"]["error_rate_delta"] > 0.01
    assert briefing["callout"]["p95_delta"] > 200
    assert briefing["comparison"]["recent_start"] == "2026-10-24"
    assert briefing["comparison"]["recent_end"] == "2026-10-30"
    assert briefing["comparison"]["prior_start"] == "2026-10-17"
    assert briefing["comparison"]["prior_end"] == "2026-10-23"
    assert briefing["comparison"]["start_weekday"] == "Saturday"
    assert briefing["comparison"]["same_weekdays"] is True
    assert "Saturday" in briefing["header_note"]
    assert briefing["series"][0]["date"] == "2026-10-01"
    assert briefing["series"][0]["in_recent"] is False
    assert briefing["series"][-1]["in_recent"] is True

    error_card = briefing["kpis"][0]
    latency_card = briefing["kpis"][1]
    volume_card = briefing["kpis"][2]
    assert error_card["raw_value"] == pytest.approx(briefing["callout"]["error_rate_recent"])
    assert error_card["tone"] == "worse"
    assert latency_card["raw_value"] == pytest.approx(briefing["callout"]["p95_recent"])
    assert latency_card["tone"] == "worse"
    assert volume_card["tone"] == "flat"
    assert "not a traffic spike" in volume_card["detail"]
    assert briefing["context_share"] > 1
    assert "fewer errors than the week before" in briefing["context"]
    assert briefing["kpis"][0]["label"] == "search error rate"
    assert "Payments-API" not in briefing["services"]
    assert briefing["table_mode"] == "services"
    assert [row["service"] for row in briefing["table"]] == sorted(
        row["service"] for row in briefing["table"]
    )


def test_service_filter_opens_that_service_day_by_day():
    cleaned = load_usage(DATA)
    fleet = build_briefing(cleaned.rows)
    search = build_briefing(cleaned.rows, service="search")
    assert search["table_mode"] == "days"
    assert search["kpis"][0]["raw_value"] == pytest.approx(fleet["kpis"][0]["raw_value"])
    assert len(search["table"]) == 7
    assert search["table"][0]["date"] == "2026-10-24"
    assert search["table"][-1]["date"] == "2026-10-30"
    assert search["table"][-1]["error_rate"] > search["table"][0]["error_rate"]
    assert search["series_label"].startswith("search")
    assert fleet["series"][0]["requests"] > search["series"][0]["requests"]
    ledger = build_briefing(cleaned.rows, service="ledger")
    assert ledger["title"].startswith("ledger")
    assert ledger["kpis"][2]["raw_value"] < search["kpis"][2]["raw_value"]


def test_search_box_filters_the_table_and_not_the_headline_numbers():
    cleaned = load_usage(DATA)
    base = build_briefing(cleaned.rows)
    narrowed = build_briefing(cleaned.rows, query="sea")
    assert [row["service"] for row in narrowed["table"]] == ["search"]
    assert narrowed["kpis"][0]["raw_value"] == pytest.approx(base["kpis"][0]["raw_value"])
    assert narrowed["title"] == base["title"]


def test_date_range_moves_the_comparison_window():
    cleaned = load_usage(DATA)
    briefing = build_briefing(
        cleaned.rows,
        start=date(2026, 10, 1),
        end=date(2026, 10, 16),
    )
    assert briefing["comparison"]["recent_start"] == "2026-10-10"
    assert briefing["comparison"]["recent_end"] == "2026-10-16"
    assert briefing["comparison"]["prior_start"] == "2026-10-03"
    assert briefing["comparison"]["prior_end"] == "2026-10-09"


def test_one_day_does_not_pretend_there_was_a_change():
    cleaned = load_usage(DATA)
    briefing = build_briefing(
        cleaned.rows,
        service="search",
        start=date(2026, 10, 9),
        end=date(2026, 10, 9),
    )
    assert briefing["title"] == "search, this window"
    assert "not a change" in briefing["dek"]
    assert briefing["table"][0]["requests"] == 273809
    assert briefing["table"][0]["cost_usd"] == 0
    assert briefing["table"][0]["errors"] == 1695


def test_page_script_is_javascript_not_plain_text():
    script = ROOT / "web" / "dist" / "main.js"
    if not script.is_file():
        pytest.skip("page is not built yet")
    client = TestClient(app)
    response = client.get("/assets/main.js")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")


def test_api_serves_the_briefing_and_rejects_a_bad_filter():
    client = TestClient(app)
    response = client.get("/api/briefing")
    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "search is getting worse"
    assert len(body["notes"]) >= 4

    unknown = client.get("/api/briefing", params={"service": "Payments-API"})
    assert unknown.status_code == 400

    backwards = client.get(
        "/api/briefing",
        params={"start": "2026-10-20", "end": "2026-10-01"},
    )
    assert backwards.status_code == 400

    ledger = client.get("/api/briefing", params={"service": "ledger"})
    assert ledger.status_code == 200
    assert ledger.json()["table_mode"] == "days"
    assert ledger.json()["title"] != "search is getting worse"
