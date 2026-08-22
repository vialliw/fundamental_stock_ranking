from stock_fundamental.fundamentals.normalize import normalize_company_facts, normalize_mapped_facts


def test_normalize_company_facts(aapl_companyfacts):
    rows = normalize_company_facts("0000320193", "AAPL", aapl_companyfacts)
    assert rows
    assert all(r["cik"] == "0000320193" for r in rows)
    assert all(r["ticker"] == "AAPL" for r in rows)
    concepts = {r["concept"] for r in rows}
    assert "RevenueFromContractWithCustomerExcludingAssessedTax" in concepts or "Revenues" in concepts


def test_normalize_mapped_facts(aapl_companyfacts, xbrl_mapping):
    rows = normalize_mapped_facts("0000320193", "AAPL", aapl_companyfacts, xbrl_mapping)
    assert rows
    metric_names = {r["metric_name"] for r in rows}
    assert "revenue" in metric_names
    assert "net_income" in metric_names
