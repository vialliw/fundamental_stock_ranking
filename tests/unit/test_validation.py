from stock_fundamental.storage.duckdb import DuckDBManager
from stock_fundamental.validation.securities import validate_securities


def test_validate_securities_multi_ticker_cik(temp_duckdb):
    temp_duckdb.insert_company("CENT", "0000887733", "Central Garden", "NMS", "5190", "Consumer", "Garden Products", "Garden")
    temp_duckdb.insert_company("CENTA", "0000887733", "Central Garden A", "NMS", "5190", "Consumer", "Garden Products", "Garden")

    report = validate_securities(temp_duckdb)
    assert report.total_companies == 2
    assert report.unique_cik_companies == 1
    assert report.unique_ticker_companies == 2
    assert len(report.multi_ticker_ciks) == 1
    assert report.multi_ticker_ciks[0]["cik"] == "0000887733"
    assert set(report.multi_ticker_ciks[0]["tickers"]) == {"CENT", "CENTA"}
    assert not report.duplicate_ticker_companies
    assert report.is_valid


def test_validate_securities_fails_on_duplicate_ranking_rows(temp_duckdb):
    temp_duckdb.insert_company("AAPL", "0000320193", "Apple Inc.", "NMS", "3571", "Technology", "Computers", "Computers")
    temp_duckdb._con.execute(
        """
        INSERT INTO ranking_results (analysis_date, cik, ticker, company_name, composite_score)
        VALUES ('2026-08-27', '0000320193', 'AAPL', 'Apple Inc.', 70.0),
               ('2026-08-27', '0000320193', 'AAPL', 'Apple Inc.', 70.0)
        """
    )

    report = validate_securities(temp_duckdb, analysis_date="2026-08-27")
    assert len(report.duplicate_ranking_rows) == 1
    assert report.duplicate_ranking_rows[0] == ("0000320193", "AAPL", 2)
    assert not report.is_valid
