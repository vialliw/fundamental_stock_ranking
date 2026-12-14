from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

logger = logging.getLogger(__name__)


class DuckDBManager:
    def __init__(self, database_path: Path) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._con = duckdb.connect(str(self.database_path))
        self._ensure_schema()

    def close(self) -> None:
        self._con.close()

    def __enter__(self) -> "DuckDBManager":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _ensure_schema(self) -> None:
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS companies (
                ticker TEXT PRIMARY KEY,
                cik TEXT NOT NULL,
                company_name TEXT,
                exchange TEXT,
                sic TEXT,
                sic_description TEXT,
                sector TEXT,
                industry TEXT,
                peer_group TEXT,
                active BOOLEAN DEFAULT TRUE
            )
            """
        )
        self._con.execute("ALTER TABLE companies ADD COLUMN IF NOT EXISTS sic_description TEXT")
        self._con.execute("ALTER TABLE companies ADD COLUMN IF NOT EXISTS sector TEXT")
        self._con.execute("ALTER TABLE companies ADD COLUMN IF NOT EXISTS industry TEXT")
        self._con.execute("ALTER TABLE companies ADD COLUMN IF NOT EXISTS peer_group TEXT")

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS filings (
                cik TEXT,
                accession_number TEXT,
                form TEXT,
                filing_date DATE,
                report_date DATE,
                acceptance_datetime TIMESTAMP,
                primary_document TEXT,
                is_amendment BOOLEAN,
                PRIMARY KEY (cik, accession_number)
            )
            """
        )
        # P5-T1 R1: additive column for SEC fileNumber.
        self._con.execute("ALTER TABLE filings ADD COLUMN IF NOT EXISTS filing_number TEXT")
        # P5-T1 R7: audit table — content discrepancies for accessions already
        # present in the registry. Existing rows are never overwritten during
        # T1; every disagreement is preserved here.
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS filings_conflicts (
                cik TEXT,
                accession_number TEXT,
                field TEXT,
                existing_value TEXT,
                new_value TEXT,
                detected_at TIMESTAMP
            )
            """
        )

        # P5-T2 R11: per-(cik,fy) authoritative FY-end resolution evidence —
        # persisted so the canonical annual window is auditable/reproducible.
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS fy_end_resolution (
                cik TEXT,
                fy INTEGER,
                population_count INTEGER,
                modal_end DATE,
                report_date DATE,
                rule_applied TEXT,
                fy_end_tie BOOLEAN,
                fact_identity_sample TEXT,
                analysis_date DATE,
                computed_at TIMESTAMP
            )
            """
        )
        # P5-T2: facts excluded from canonical annual selection, with reason
        # (duration_out_of_window, transition_or_stub, ambiguous_period...).
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS annual_selection_audit (
                cik TEXT,
                ticker TEXT,
                metric_name TEXT,
                fy INTEGER,
                accn TEXT,
                start_date DATE,
                end_date DATE,
                filed DATE,
                reason TEXT,
                analysis_date DATE
            )
            """
        )
        # P5-T5 R32: same-identity/different-content fact quarantine — never
        # silent overwrite or discard.
        self._con.execute(
            "CREATE SEQUENCE IF NOT EXISTS fact_conflicts_seq START 1"
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS fact_conflicts (
                id INTEGER DEFAULT nextval('fact_conflicts_seq'),
                table_name TEXT,
                cik TEXT,
                identity_hash TEXT,
                field TEXT,
                existing_value TEXT,
                incoming_value TEXT,
                recorded_at TIMESTAMP
            )
            """
        )

        # P5-T4a R18: operator-initiated deletions are logged here; the log
        # itself is never subject to retention.
        self._con.execute(
            "CREATE SEQUENCE IF NOT EXISTS deletion_log_seq START 1"
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS deletion_log (
                id INTEGER PRIMARY KEY DEFAULT nextval('deletion_log_seq'),
                deleted_at TIMESTAMP DEFAULT now(),
                table_name TEXT,
                predicate TEXT,
                rows_affected BIGINT,
                operator_note TEXT
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS raw_facts (
                cik TEXT,
                ticker TEXT,
                taxonomy TEXT,
                concept TEXT,
                unit TEXT,
                value DOUBLE,
                start_date DATE,
                end_date DATE,
                instant_date DATE,
                fy INTEGER,
                fp TEXT,
                form TEXT,
                filed DATE,
                frame TEXT,
                accn TEXT
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS normalized_facts (
                cik TEXT,
                ticker TEXT,
                metric_name TEXT,
                concept TEXT,
                unit TEXT,
                value DOUBLE,
                start_date DATE,
                end_date DATE,
                instant_date DATE,
                fy INTEGER,
                fp TEXT,
                form TEXT,
                filed DATE,
                frame TEXT,
                accn TEXT
            )
            """
        )
        # P5-T5 R31/R34: cik indexes so per-company identity checks don't
        # full-scan the fact tables on every ingest batch.
        self._con.execute(
            "CREATE INDEX IF NOT EXISTS idx_normalized_facts_cik ON normalized_facts(cik)"
        )
        self._con.execute(
            "CREATE INDEX IF NOT EXISTS idx_raw_facts_cik ON raw_facts(cik)"
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS fundamental_metrics (
                cik TEXT,
                ticker TEXT,
                analysis_date DATE,
                available_date DATE,
                period_end DATE,
                period_type TEXT,
                metric_name TEXT,
                metric_value DOUBLE,
                source_accn TEXT
            )
            """
        )
        self._con.execute("ALTER TABLE fundamental_metrics ADD COLUMN IF NOT EXISTS analysis_date DATE")
        # P0.4 filing/data provenance (DEC-009/010)
        self._con.execute("ALTER TABLE fundamental_metrics ADD COLUMN IF NOT EXISTS source_form TEXT")
        self._con.execute("ALTER TABLE fundamental_metrics ADD COLUMN IF NOT EXISTS source_filing_date DATE")
        # P0.4-fix D2 (DEC-009/AC7): fy/fp recoverable from fundamental_metrics
        # without joining to normalized_facts.
        self._con.execute("ALTER TABLE fundamental_metrics ADD COLUMN IF NOT EXISTS fy INTEGER")
        self._con.execute("ALTER TABLE fundamental_metrics ADD COLUMN IF NOT EXISTS fp TEXT")
        # P5-T2 R12: which ordering rule decided the winning fact
        # (filed / acceptance_datetime / accession fallback label).
        self._con.execute("ALTER TABLE fundamental_metrics ADD COLUMN IF NOT EXISTS ordering_fallback TEXT")
        # P5-T3 R14: mixed-period flag for derived ratios whose component ends differ.
        self._con.execute("ALTER TABLE fundamental_metrics ADD COLUMN IF NOT EXISTS period_end_flag TEXT")

        # P5-T4b R22/R24/R25/R26: run lifecycle + versioning.
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT,
                analysis_date DATE,
                methodology_version TEXT,
                status TEXT,
                started_at TIMESTAMP,
                completed_at TIMESTAMP,
                supersedes_run_id TEXT,
                error_summary TEXT,
                git_commit TEXT,
                config_hash TEXT,
                xbrl_mapping_hash TEXT,
                universe_hash TEXT,
                reference_distribution_hash TEXT,
                fact_manifest_hash TEXT,
                source TEXT
            )
            """
        )
        self._con.execute(
            "CREATE TABLE IF NOT EXISTS run_universe (run_id TEXT, ticker TEXT)"
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS run_reference (
                run_id TEXT, factor TEXT, lower DOUBLE, upper DOUBLE,
                reference_blob TEXT
            )
            """
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS run_manifest (
                run_id TEXT, manifest_json TEXT, digest TEXT,
                fact_keys_blob BLOB, computed_at TIMESTAMP
            )
            """
        )
        # run_id ALTERs + default views run after all three output tables
        # exist — see the deferred block near the end of _init.

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS factor_scores (
                analysis_date DATE,
                ticker TEXT,
                factor_name TEXT,
                factor_value DOUBLE,
                score DOUBLE
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS ranking_results (
                analysis_date DATE,
                rank INTEGER,
                ticker TEXT,
                company_name TEXT,
                cik TEXT,
                sector TEXT,
                industry TEXT,
                peer_group TEXT,
                composite_score DOUBLE,
                data_quality_score DOUBLE,
                growth_score DOUBLE,
                profitability_score DOUBLE,
                cash_generation_score DOUBLE,
                balance_sheet_score DOUBLE,
                shareholder_quality_score DOUBLE,
                stability_score DOUBLE,
                latest_filing_date DATE,
                latest_fiscal_period TEXT,
                missing_factors TEXT,
                growth_coverage DOUBLE,
                profitability_coverage DOUBLE,
                cash_generation_coverage DOUBLE,
                balance_sheet_coverage DOUBLE,
                shareholder_quality_coverage DOUBLE,
                stability_coverage DOUBLE,
                why_good TEXT,
                why_bad TEXT,
                quadrant TEXT,
                quadrant_intensity DOUBLE
            )
            """
        )
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS sector TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS industry TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS fundamental_percentile DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS fundamental_bucket TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS confidence_adjusted_score DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS data_completeness_score DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS missing_factors TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS growth_coverage DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS profitability_coverage DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS cash_generation_coverage DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS balance_sheet_coverage DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS shareholder_quality_coverage DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS stability_coverage DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS why_good TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS why_bad TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS investment_status TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS red_flags TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS positive_flags TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS red_flag_count INTEGER")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS positive_flag_count INTEGER")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS sector_rank INTEGER")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS industry_rank INTEGER")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS sector_count INTEGER")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS industry_count INTEGER")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS best_in_industry BOOLEAN")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS peer_group TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS peer_group_rank INTEGER")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS peer_group_count INTEGER")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS best_in_peer_group BOOLEAN")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS score_change_1q DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS score_change_1y DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS quality_trend TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS fundamental_momentum DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS quadrant TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS quadrant_intensity DOUBLE")
        # P1.2: momentum fields
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS slope DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS momentum_observation_count INTEGER")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS momentum_history_years DOUBLE")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS momentum_confidence DOUBLE")
        # P0.4 per-ticker primary filing provenance (DEC-009)
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS primary_source_accn TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS primary_source_form TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS primary_source_filing_date DATE")
        # P1.1: methodology version on ranking_results (stored via store_ranking)
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS methodology_version TEXT")

        # P1.1: historical factor scores (historical reconstruction engine)
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS historical_scores (
                ticker TEXT,
                snapshot_date DATE,
                methodology_version TEXT,
                composite_score DOUBLE,
                growth_score DOUBLE,
                profitability_score DOUBLE,
                cash_generation_score DOUBLE,
                balance_sheet_score DOUBLE,
                shareholder_quality_score DOUBLE,
                stability_score DOUBLE,
                data_quality_score DOUBLE,
                snapshot_observation_count INTEGER
            )
            """
        )
        # P5-T6 R36: bitemporal universe membership intervals.
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS company_membership (
                ticker TEXT,
                valid_from DATE,
                valid_to DATE,
                recorded_at TIMESTAMP,
                confidence TEXT,
                source TEXT
            )
            """
        )
        # P5-T7 R42/R45: fact status records — keyed by the R31 identity
        # string; latest recorded_at per identity wins. 'withdrawn' rows are
        # excluded from winner selection; other statuses are informational.
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS fact_status (
                table_name TEXT,
                cik TEXT,
                identity_key TEXT,
                fact_status TEXT,
                evidence TEXT,
                reason TEXT,
                recorded_at TIMESTAMP
            )
            """
        )
        # P5-T7 R43/R44: amendment link candidates — evidence, not proof.
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS amendment_links (
                cik TEXT,
                amended_accn TEXT,
                amendment_accn TEXT,
                base_form TEXT,
                report_date DATE,
                confidence TEXT,
                rationale TEXT,
                amendment_scope TEXT,
                recorded_at TIMESTAMP
            )
            """
        )
        # P5-T7 R46: company metadata history (sic minimum).
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS company_metadata_history (
                ticker TEXT,
                field TEXT,
                value TEXT,
                valid_from DATE,
                recorded_at TIMESTAMP,
                confidence TEXT,
                source TEXT
            )
            """
        )
        # P5-T7 R47: per-component provenance for TTM + derived ratios.
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS metric_components (
                run_id TEXT,
                cik TEXT,
                ticker TEXT,
                analysis_date DATE,
                metric_name TEXT,
                fy INTEGER,
                component_metric TEXT,
                component_accn TEXT,
                component_filed TIMESTAMP,
                component_end DATE,
                component_value DOUBLE
            )
            """
        )
        # P5-T7 R49: write-once raw artifact registry.
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS raw_artifacts (
                artifact_id TEXT,
                cik TEXT,
                endpoint TEXT,
                retrieved_at TIMESTAMP,
                sec_context TEXT,
                sha256 TEXT,
                storage_key TEXT UNIQUE,
                parser_version TEXT
            )
            """
        )
        # P5-T6 R41: score-type separation — pit_strict and comparability
        # coexist, so uniqueness gains score_type (migrate the old index).
        self._con.execute(
            "ALTER TABLE historical_scores "
            "ADD COLUMN IF NOT EXISTS score_type TEXT"
        )
        self._con.execute(
            "ALTER TABLE historical_scores "
            "ADD COLUMN IF NOT EXISTS membership_label TEXT"
        )
        self._con.execute(
            "UPDATE historical_scores SET score_type='comparability' "
            "WHERE score_type IS NULL"
        )
        self._con.execute("DROP INDEX IF EXISTS idx_historical_scores_unique")
        self._con.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_historical_scores_unique "
            "ON historical_scores (ticker, snapshot_date, methodology_version, "
            "score_type)"
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS ingestion_log (
                ticker TEXT,
                cik TEXT,
                stage TEXT,
                status TEXT,
                duration_seconds DOUBLE,
                retrieved_at TIMESTAMP,
                error TEXT
            )
            """
        )

        # ---- P3.1 market data schema (v5 reconstruction contract) ----
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS market_prices (
                ticker VARCHAR NOT NULL,
                price_date DATE NOT NULL,
                close DOUBLE,
                normalized_close DOUBLE,
                split_adj_close DOUBLE,
                adj_close DOUBLE,
                volume DOUBLE,
                price_currency VARCHAR,
                close_basis VARCHAR NOT NULL,
                reconstruction_status VARCHAR,
                price_status VARCHAR NOT NULL,
                reconstruction_factor DOUBLE,
                factor_event_count INTEGER,
                normalization_cutoff DATE,
                factor_set_hash VARCHAR,
                reconstruction_version VARCHAR,
                reconstruction_policy_version VARCHAR,
                reconstruction_policy_hash VARCHAR,
                source VARCHAR NOT NULL,
                provider_version VARCHAR NOT NULL,
                provider_symbol VARCHAR,
                retrieved_at TIMESTAMP NOT NULL,
                PRIMARY KEY (ticker, price_date, source)
            )
            """
        )
        # State-matrix constraint: UNAVAILABLE rows must carry close NULL.
        try:
            self._con.execute(
                "ALTER TABLE market_prices ADD CONSTRAINT "
                "mp_state_matrix CHECK ("
                "  NOT (close_basis = 'RECONSTRUCTED_RAW' AND "
                "       reconstruction_status = 'UNAVAILABLE' AND "
                "       close IS NOT NULL))"
            )
        except Exception:
            # DuckDB lacks ALTER ADD CONSTRAINT on some versions; the
            # Python store boundary enforces the same invariant.
            pass

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS market_corporate_actions (
                ticker VARCHAR NOT NULL,
                source VARCHAR NOT NULL,
                event_lineage_id VARCHAR NOT NULL,
                ex_date DATE NOT NULL,
                capital_adjustment_factor_raw TEXT NOT NULL,
                capital_adjustment_factor_decimal DECIMAL(38,18),
                capital_adjustment_factor DOUBLE,
                factor_parse_status VARCHAR NOT NULL,
                provider_event_type VARCHAR,
                canonical_event_class VARCHAR NOT NULL,
                classification_source VARCHAR,
                classification_method VARCHAR NOT NULL,
                classification_version VARCHAR NOT NULL,
                classification_evidence_ref VARCHAR,
                classification_status VARCHAR NOT NULL,
                share_count_factor DECIMAL(38,18),
                share_factor_source VARCHAR,
                share_factor_method VARCHAR,
                share_factor_version VARCHAR,
                share_factor_evidence_ref VARCHAR,
                share_factor_status VARCHAR,
                event_identity_method VARCHAR NOT NULL,
                event_identity_version VARCHAR NOT NULL,
                source_event_id VARCHAR,
                retrieved_at TIMESTAMP NOT NULL,
                PRIMARY KEY (ticker, source, event_lineage_id)
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS market_corporate_action_history (
                history_action VARCHAR NOT NULL,
                reason VARCHAR,
                matching_outcome VARCHAR,
                recorded_at TIMESTAMP NOT NULL,
                ticker VARCHAR NOT NULL,
                source VARCHAR NOT NULL,
                event_lineage_id VARCHAR NOT NULL,
                ex_date DATE,
                capital_adjustment_factor_raw TEXT,
                capital_adjustment_factor_decimal DECIMAL(38,18),
                capital_adjustment_factor DOUBLE,
                provider_event_type VARCHAR,
                canonical_event_class VARCHAR,
                classification_source VARCHAR,
                classification_method VARCHAR,
                classification_version VARCHAR,
                classification_evidence_ref VARCHAR,
                classification_status VARCHAR,
                share_count_factor DECIMAL(38,18),
                share_factor_source VARCHAR,
                share_factor_method VARCHAR,
                share_factor_version VARCHAR,
                share_factor_evidence_ref VARCHAR,
                share_factor_status VARCHAR,
                event_identity_method VARCHAR,
                event_identity_version VARCHAR,
                source_event_id VARCHAR,
                factor_parse_status VARCHAR,
                retrieved_at TIMESTAMP
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS market_factor_sets (
                factor_set_hash VARCHAR PRIMARY KEY,
                canonical_payload TEXT NOT NULL,
                ticker VARCHAR NOT NULL,
                source VARCHAR NOT NULL,
                provider_version VARCHAR NOT NULL,
                reconstruction_version VARCHAR NOT NULL,
                normalization_cutoff DATE NOT NULL,
                created_at TIMESTAMP NOT NULL
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS market_reconstruction_policies (
                reconstruction_policy_hash VARCHAR PRIMARY KEY,
                reconstruction_policy_version VARCHAR NOT NULL,
                canonical_payload TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS reconstruction_qualification_history (
                factor_set_hash VARCHAR NOT NULL,
                reconstruction_policy_hash VARCHAR NOT NULL,
                validation_result VARCHAR NOT NULL CHECK
                    (validation_result IN ('PASS','FAIL')),
                validation_evidence_ref VARCHAR NOT NULL,
                validated_at TIMESTAMP NOT NULL,
                PRIMARY KEY (factor_set_hash, reconstruction_policy_hash)
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS market_price_reconstruction_history (
                ticker VARCHAR NOT NULL,
                price_date DATE NOT NULL,
                source VARCHAR NOT NULL,
                provider_version VARCHAR NOT NULL,
                reconstruction_version VARCHAR NOT NULL,
                factor_set_hash VARCHAR,
                reconstruction_policy_version VARCHAR,
                reconstruction_policy_hash VARCHAR,
                normalized_close DOUBLE,
                reconstruction_factor DOUBLE,
                factor_event_count INTEGER,
                computed_close DOUBLE,
                normalization_cutoff DATE,
                validation_result VARCHAR NOT NULL,
                failure_stage VARCHAR,
                failure_reason VARCHAR,
                validation_evidence_ref VARCHAR NOT NULL,
                computed_at TIMESTAMP NOT NULL
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS valuation_invalidation_events (
                invalidation_id VARCHAR NOT NULL PRIMARY KEY,
                ticker VARCHAR NOT NULL,
                source VARCHAR NOT NULL,
                dependency_change VARCHAR NOT NULL,
                dependency_ref VARCHAR NOT NULL,
                affected_price_date_start DATE NOT NULL,
                affected_price_date_end DATE NOT NULL,
                recorded_at TIMESTAMP NOT NULL
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS valuation_invalidation_acks (
                ack_id VARCHAR NOT NULL PRIMARY KEY,
                invalidation_id VARCHAR NOT NULL,
                consumer VARCHAR NOT NULL,
                consumed_scope VARCHAR NOT NULL,
                acknowledged_at TIMESTAMP NOT NULL
            )
            """
        )

        # ---- P3.2 valuation payload on ranking_results (v7, 57 cols) ----
        for ddl in (
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "valuation_evaluated BOOLEAN",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "price_asof_date DATE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "shares_outstanding_instant_date DATE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "shares_outstanding_filed DATE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "cash_instant_date DATE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS cash_filed DATE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "total_debt_instant_date DATE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "total_debt_filed DATE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "price_retrieved_at TIMESTAMP",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "price_lag_days INTEGER",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "share_roll_event_count INTEGER",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "raw_close_asof DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "shares_outstanding_asof DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "shares_on_price_basis DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "share_roll_factor DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS cash_asof DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "total_debt_asof DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS revenue_ttm DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "net_income_ttm DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS ebitda_ttm DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS fcf_ttm DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "diluted_eps_ttm_current DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "diluted_eps_ttm_prior DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "eps_growth_ttm_pct DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS market_cap DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "enterprise_value DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS pe_ttm DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS ev_ebitda DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS ev_sales DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS p_fcf DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS fcf_yield DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS peg DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS price_status TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS price_source TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "price_source_version TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "price_provider_symbol TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "price_currency TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "price_currency_basis TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "price_close_basis TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "price_reconstruction_status TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "price_factor_set_hash TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "price_reconstruction_policy_hash TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "price_availability_rule TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "valuation_currency TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "market_cap_currency TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "market_cap_components TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "shares_outstanding_concept TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "shares_outstanding_accn TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "shares_outstanding_unit TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS cash_concept TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS cash_accn TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS cash_unit TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "total_debt_concept TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "total_debt_accn TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "total_debt_unit TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "valuation_ttm_provenance TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "valuation_missing_reasons TEXT",
        ):
            self._con.execute(ddl)

        # ---- P3.3 relative valuation on ranking_results (v2) ----
        # Both-dimension schema superset for the frozen six metrics:
        # runtime populates the config-declared dimension only; the
        # non-declared family stays NULL (review-1 MF3/Q5).
        _P33_TYPES = {
            "median": "DOUBLE",
            "percentile": "DOUBLE",
            "observation_n": "BIGINT",
            "reliability": "TEXT",
            "level": "TEXT",
            "group": "TEXT",
        }
        for _m in ("pe_ttm", "ev_ebitda", "ev_sales", "p_fcf", "fcf_yield", "peg"):
            for _d in ("peer_group", "industry"):
                for _s, _t in _P33_TYPES.items():
                    self._con.execute(
                        f'ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS '
                        f'"{_m}_{_d}_{_s}" {_t}'
                    )
        for ddl in (
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "valuation_score DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "valuation_metric_coverage DOUBLE",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "valuation_metric_count BIGINT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "valuation_status TEXT",
            "ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            "valuation_relative_reasons TEXT",
        ):
            self._con.execute(ddl)

        # ---- P3.2 governance + dependency-channel tables (v7 R8) ----
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS issuer_classes (
                issuer_key VARCHAR NOT NULL,
                ticker VARCHAR NOT NULL,
                economic_class_id VARCHAR NOT NULL,
                instrument_role VARCHAR NOT NULL,
                provenance_ref VARCHAR NOT NULL,
                map_version INTEGER NOT NULL,
                PRIMARY KEY (issuer_key, ticker, map_version)
            )
            """
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS adr_ratio_history (
                issuer_key VARCHAR NOT NULL,
                adr_ticker VARCHAR NOT NULL,
                effective_date DATE NOT NULL,
                revision_seq INTEGER NOT NULL,
                ratio DECIMAL(38,18) NOT NULL,
                public_at TIMESTAMP,
                public_by_date DATE NOT NULL,
                provenance_ref VARCHAR NOT NULL,
                map_version INTEGER NOT NULL,
                PRIMARY KEY (issuer_key, adr_ticker, effective_date,
                             revision_seq, map_version)
            )
            """
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS issuer_class_fact_bindings (
                issuer_key VARCHAR NOT NULL,
                economic_class_id VARCHAR NOT NULL,
                map_version INTEGER NOT NULL,
                fact_identity_hash VARCHAR NOT NULL,
                cik VARCHAR,
                ticker VARCHAR,
                taxonomy VARCHAR,
                concept VARCHAR,
                accn VARCHAR,
                filed DATE,
                form VARCHAR,
                fy INTEGER,
                fp VARCHAR,
                frame VARCHAR,
                start_date DATE,
                end_date DATE,
                instant_date DATE,
                unit VARCHAR,
                value DOUBLE,
                provenance_ref VARCHAR NOT NULL,
                PRIMARY KEY (issuer_key, economic_class_id, map_version,
                             fact_identity_hash)
            )
            """
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS governance_snapshots (
                map_version INTEGER PRIMARY KEY,
                manifest_hash VARCHAR NOT NULL,
                diff_hash VARCHAR NOT NULL,
                emitted_at TIMESTAMP NOT NULL,
                provenance_ref VARCHAR NOT NULL
            )
            """
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS fact_adjudications (
                fact_identity_hash VARCHAR NOT NULL,
                revision_seq INTEGER NOT NULL,
                action VARCHAR NOT NULL,
                role_override VARCHAR,
                reason_code VARCHAR NOT NULL,
                cik VARCHAR,
                ticker VARCHAR,
                taxonomy VARCHAR,
                concept VARCHAR,
                accn VARCHAR,
                filed DATE,
                form VARCHAR,
                fy INTEGER,
                fp VARCHAR,
                frame VARCHAR,
                start_date DATE,
                end_date DATE,
                instant_date DATE,
                unit VARCHAR,
                value DOUBLE,
                public_at TIMESTAMP NULL,
                public_by_date DATE NOT NULL,
                provenance_ref VARCHAR NOT NULL,
                PRIMARY KEY (fact_identity_hash, revision_seq)
            )
            """
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS valuation_dependency_events (
                event_id VARCHAR PRIMARY KEY,
                event_type VARCHAR NOT NULL,
                issuer_key VARCHAR NOT NULL,
                map_version INTEGER NOT NULL,
                affected_scope TEXT NOT NULL,
                emitted_at TIMESTAMP NOT NULL,
                provenance_ref VARCHAR NOT NULL
            )
            """
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS valuation_dependency_acks (
                event_id VARCHAR NOT NULL,
                consumer VARCHAR NOT NULL,
                consumed_at TIMESTAMP NOT NULL,
                consumed_scope TEXT NOT NULL,
                PRIMARY KEY (event_id, consumer)
            )
            """
        )
        # P3.6: append-only classification observation snapshots from
        # external classification sources (e.g. yfinance via the flight
        # service). Never updated; each import is an immutable batch_id.
        # P3.7: per-dimension provider provenance + production-eligibility
        # flag (v5 spec R2/R2b — raw inputs + canonical + winner +
        # disposition frozen per observation).
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS classification_observations (
                ticker VARCHAR NOT NULL,
                provider_symbol VARCHAR NOT NULL,
                source VARCHAR NOT NULL,
                sector VARCHAR,
                industry VARCHAR,
                quote_type VARCHAR,
                observed_at TIMESTAMP NOT NULL,
                batch_id VARCHAR NOT NULL,
                raw_finviz_sector VARCHAR,
                raw_finviz_industry VARCHAR,
                raw_yahoo_sector VARCHAR,
                raw_yahoo_industry VARCHAR,
                sector_winning_source VARCHAR,
                industry_winning_source VARCHAR,
                sector_conflict_disposition VARCHAR,
                industry_conflict_disposition VARCHAR,
                source_finviz_snapshot VARCHAR,
                eligible BOOLEAN DEFAULT FALSE,
                PRIMARY KEY (ticker, batch_id)
            )
            """
        )
        for _col, _typ in [
            ("raw_finviz_sector", "VARCHAR"), ("raw_finviz_industry", "VARCHAR"),
            ("raw_yahoo_sector", "VARCHAR"), ("raw_yahoo_industry", "VARCHAR"),
            ("sector_winning_source", "VARCHAR"),
            ("industry_winning_source", "VARCHAR"),
            ("sector_conflict_disposition", "VARCHAR"),
            ("industry_conflict_disposition", "VARCHAR"),
            ("source_finviz_snapshot", "VARCHAR"),
            ("eligible", "BOOLEAN DEFAULT FALSE"),
        ]:
            self._con.execute(
                f"ALTER TABLE classification_observations "
                f"ADD COLUMN IF NOT EXISTS {_col} {_typ}")

        # ---- P3.8-I2 filing-level iXBRL shares acquisition ----
        # Append-only fact store for member-dimensioned dei:ECS /
        # us-gaap:CSSO facts recovered from filing primary documents
        # (the companyfacts bulk channel drops member dims structurally).
        # raw_facts cannot represent the member dimension — this table
        # carries it explicitly (context/member decode + full provenance).
        # fact_id is a deterministic content hash: re-acquisition of the
        # same immutable filing yields the same id, so the anti-join
        # insert is idempotent (first-write-wins, existing rows never
        # mutated).
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS sec_shares_facts (
                fact_id VARCHAR NOT NULL PRIMARY KEY,
                ticker VARCHAR NOT NULL,
                cik VARCHAR NOT NULL,
                accession_number VARCHAR NOT NULL,
                form VARCHAR,
                filing_date DATE,
                report_date DATE,
                acceptance_datetime TIMESTAMP,
                primary_document VARCHAR,
                source_url VARCHAR,
                source_sha256 VARCHAR,
                concept VARCHAR NOT NULL,
                taxonomy VARCHAR,
                unit VARCHAR,
                value DOUBLE,
                raw_text VARCHAR,
                scale INTEGER,
                sign VARCHAR,
                decimals VARCHAR,
                context_ref VARCHAR,
                instant_date DATE,
                start_date DATE,
                end_date DATE,
                axis VARCHAR,
                member VARCHAR,
                extra_dims VARCHAR,
                member_class VARCHAR,
                member_disposition VARCHAR,
                eligible BOOLEAN NOT NULL,
                exclusion_reason VARCHAR,
                entity_cik VARCHAR,
                batch_id VARCHAR NOT NULL,
                acquired_at TIMESTAMP NOT NULL,
                pit_eligible BOOLEAN NOT NULL,
                pit_ineligible_source BOOLEAN,
                cutoff_date DATE NOT NULL
            )
            """
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS sec_shares_acquisition_runs (
                batch_id VARCHAR NOT NULL,
                ticker VARCHAR NOT NULL,
                cik VARCHAR,
                outcome VARCHAR NOT NULL,
                reason VARCHAR,
                filings_considered INTEGER,
                filings_fetched INTEGER,
                facts_extracted INTEGER,
                facts_eligible INTEGER,
                winning_accn VARCHAR,
                winning_form VARCHAR,
                winning_filed DATE,
                winning_instant DATE,
                ran_at TIMESTAMP NOT NULL,
                cutoff_date DATE NOT NULL,
                PRIMARY KEY (batch_id, ticker)
            )
            """
        )

        # ---- P3.9 class-binding registry (v4 spec R0/R4/R7/R9/R10) ----
        # Append-only governance tables. Rows are immutable evidence
        # records: the Python write path (stock_fundamental.valuation.
        # bindings) exposes only INSERT helpers; no code path mutates or
        # removes registry rows. Lifecycle lives in binding_events, human
        # adjudication in binding_reviews, per-issuer-as-of economic-unit
        # enumeration in class_inventory. class_bindings deliberately has
        # NO status column — usability is derived at read time from the
        # dual PIT timestamps + review approvals + event stream.
        #
        # R7 (O3 ruling): this registry is the sole authority for class
        # equivalence. issuer_class_fact_bindings is a deterministic
        # derived cache carrying registry row ids + version provenance;
        # it must never independently authorize equivalence.
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS class_bindings (
                binding_id VARCHAR NOT NULL PRIMARY KEY,
                cik VARCHAR NOT NULL,
                class_label VARCHAR NOT NULL,
                binding_type VARCHAR NOT NULL CHECK (binding_type IN (
                    'LISTED_TICKER', 'CONVERTIBLE_EQUIVALENT',
                    'UNLISTED_EQUIVALENT', 'UNLISTED_NONBINDING',
                    'ADR_RATIO')),
                target_ticker VARCHAR,
                conversion_direction VARCHAR,
                conversion_ratio DECIMAL(38,18),
                conversion_restrictions TEXT,
                economic_rights TEXT,
                evidence_accn VARCHAR NOT NULL,
                evidence_section VARCHAR,
                evidence_sha256 VARCHAR NOT NULL,
                effective_from TIMESTAMP NOT NULL,
                evidence_accepted_at TIMESTAMP NOT NULL,
                supersedes VARCHAR,
                created_at TIMESTAMP NOT NULL,
                source VARCHAR NOT NULL
            )
            """
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS binding_events (
                event_id VARCHAR NOT NULL PRIMARY KEY,
                binding_id VARCHAR NOT NULL,
                event_type VARCHAR NOT NULL CHECK (event_type IN (
                    'SUSPENDED', 'REINSTATED', 'TERMINATED')),
                effective_from TIMESTAMP NOT NULL,
                evidence_known_at TIMESTAMP NOT NULL,
                provenance VARCHAR NOT NULL,
                created_at TIMESTAMP NOT NULL
            )
            """
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS binding_reviews (
                review_id VARCHAR NOT NULL PRIMARY KEY,
                subject_type VARCHAR NOT NULL DEFAULT 'BINDING',
                binding_id VARCHAR NOT NULL,
                reviewer VARCHAR NOT NULL,
                evidence_inspected TEXT NOT NULL,
                decision VARCHAR NOT NULL CHECK (decision IN (
                    'APPROVED', 'REJECTED', 'REVOKED')),
                rationale TEXT,
                review_at TIMESTAMP NOT NULL,
                created_at TIMESTAMP NOT NULL
            )
            """
        )
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS class_inventory (
                inventory_id VARCHAR NOT NULL PRIMARY KEY,
                cik VARCHAR NOT NULL,
                as_of TIMESTAMP NOT NULL,
                economic_units TEXT NOT NULL,
                incorporated_filings TEXT NOT NULL,
                latest_filing_accepted_at TIMESTAMP,
                provenance VARCHAR NOT NULL,
                created_at TIMESTAMP NOT NULL
            )
            """
        )

        # P5-T4b R24: run_id on all output tables — deferred until the
        # tables themselves exist (fundamental_metrics/ranking_results/
        # historical_scores are created above).
        for t in ("fundamental_metrics", "ranking_results", "historical_scores"):
            self._con.execute(
                f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS run_id TEXT"
            )

        # P5-T4b R23: default read views — per analysis_date, prefer the
        # completed run; fall back to legacy_unverified where no completed
        # run covers that date (transitional). superseded/failed/running
        # never surface through the default views.
        for base in ("fundamental_metrics", "ranking_results"):
            self._con.execute(
                f"""
                CREATE OR REPLACE VIEW {base}_default AS
                SELECT t.* FROM {base} t LEFT JOIN runs r ON r.run_id = t.run_id
                WHERE r.status = 'completed'
                   OR ((r.status = 'legacy_unverified' OR t.run_id IS NULL)
                       AND NOT EXISTS (
                           SELECT 1 FROM runs r2
                           JOIN {base} t2 ON t2.run_id = r2.run_id
                           WHERE r2.status = 'completed'
                             AND r2.analysis_date = t.analysis_date))
                """
            )
        self._con.execute(
            """
            CREATE OR REPLACE VIEW historical_scores_default AS
            SELECT t.* FROM historical_scores t LEFT JOIN runs r ON r.run_id = t.run_id
            WHERE t.run_id IS NULL OR r.status IN ('completed', 'legacy_unverified')
            """
        )

    def insert_sec_shares_facts(self, rows: list[dict[str, Any]]) -> int:
        """Append filing-level share facts; idempotent on fact_id.

        Anti-join dedupe: rows whose fact_id already exists are skipped
        (first-write-wins — an immutable SEC filing's extracted facts
        never change), so a re-run appends zero rows.
        """
        if not rows:
            return 0
        df = pd.DataFrame(rows)
        for col in ("filing_date", "report_date", "instant_date",
                    "start_date", "end_date", "cutoff_date"):
            df[col] = pd.to_datetime(df[col], errors="coerce").dt.date
        df["acceptance_datetime"] = pd.to_datetime(
            df["acceptance_datetime"], errors="coerce", utc=True
        ).dt.tz_localize(None)
        df["acquired_at"] = pd.to_datetime(
            df["acquired_at"], errors="coerce", utc=True
        ).dt.tz_localize(None)
        cols = [
            "fact_id", "ticker", "cik", "accession_number", "form",
            "filing_date", "report_date", "acceptance_datetime",
            "primary_document", "source_url", "source_sha256",
            "concept", "taxonomy", "unit", "value", "raw_text", "scale",
            "sign", "decimals", "context_ref", "instant_date",
            "start_date", "end_date", "axis", "member", "extra_dims",
            "member_class", "member_disposition", "eligible",
            "exclusion_reason", "entity_cik", "batch_id", "acquired_at",
            "pit_eligible", "pit_ineligible_source", "cutoff_date",
        ]
        df = df.reindex(columns=cols)
        # intra-batch dedupe: an identical fact tagged twice in one
        # document shares fact_id — first occurrence wins
        df = df.drop_duplicates(subset=["fact_id"], keep="first")
        self._con.register("sec_shares_df", df)
        before = self._con.execute(
            "SELECT COUNT(*) FROM sec_shares_facts"
        ).fetchall()[0][0]
        col_list = ", ".join(cols)
        self._con.execute(
            f"INSERT INTO sec_shares_facts ({col_list}) "
            f"SELECT {col_list} FROM sec_shares_df s "
            f"WHERE NOT EXISTS (SELECT 1 FROM sec_shares_facts t "
            f"WHERE t.fact_id = s.fact_id)"
        ).fetchall()
        self._con.unregister("sec_shares_df")
        after = self._con.execute(
            "SELECT COUNT(*) FROM sec_shares_facts"
        ).fetchall()[0][0]
        return int(after - before)

    def upsert_sec_shares_runs(self, rows: list[dict[str, Any]]) -> int:
        """Record per-ticker acquisition outcomes for a batch.

        INSERT OR REPLACE keyed (batch_id, ticker): re-persisting the
        same batch's run rows is byte-identical.
        """
        if not rows:
            return 0
        df = pd.DataFrame(rows)
        df["winning_filed"] = pd.to_datetime(
            df["winning_filed"], errors="coerce"
        ).dt.date
        df["winning_instant"] = pd.to_datetime(
            df["winning_instant"], errors="coerce"
        ).dt.date
        df["cutoff_date"] = pd.to_datetime(
            df["cutoff_date"], errors="coerce"
        ).dt.date
        df["ran_at"] = pd.to_datetime(
            df["ran_at"], errors="coerce", utc=True
        ).dt.tz_localize(None)
        cols = [
            "batch_id", "ticker", "cik", "outcome", "reason",
            "filings_considered", "filings_fetched", "facts_extracted",
            "facts_eligible", "winning_accn", "winning_form",
            "winning_filed", "winning_instant", "ran_at", "cutoff_date",
        ]
        df = df.reindex(columns=cols)
        self._con.register("sec_runs_df", df)
        col_list = ", ".join(cols)
        self._con.execute(
            f"INSERT OR REPLACE INTO sec_shares_acquisition_runs "
            f"({col_list}) SELECT {col_list} FROM sec_runs_df"
        )
        self._con.unregister("sec_runs_df")
        return len(rows)

    def store_classification_observations(self, df: pd.DataFrame) -> int:
        """Append a batch of classification observations (P3.6).

        Append-only: duplicate (ticker, batch_id) raises rather than
        overwriting — a batch is an immutable snapshot.
        """
        if df.empty:
            return 0
        cols = [
            "ticker", "provider_symbol", "source", "sector", "industry",
            "quote_type", "observed_at", "batch_id",
            "raw_finviz_sector", "raw_finviz_industry",
            "raw_yahoo_sector", "raw_yahoo_industry",
            "sector_winning_source", "industry_winning_source",
            "sector_conflict_disposition",
            "industry_conflict_disposition",
            "source_finviz_snapshot", "eligible",
        ]
        present = [c for c in cols if c in df.columns]
        self._con.register("obs_df", df[present])
        col_list = ", ".join(present)
        self._con.execute(
            f"INSERT INTO classification_observations ({col_list}) "
            f"SELECT {col_list} FROM obs_df"
        )
        return len(df)

    def latest_classification_observations(self, source: str = "yfinance") -> pd.DataFrame:
        """Return the most recent batch's observations for a source."""
        return self.query_df(
            """
            SELECT * FROM classification_observations
            WHERE source = ?
              AND batch_id = (
                  SELECT MAX(batch_id) FROM classification_observations
                  WHERE source = ?
              )
            """,
            [source, source],
        )

    def insert_company(
        self,
        ticker: str,
        cik: str,
        name: str,
        exchange: str | None,
        sic: str | None,
        sector: str | None = None,
        industry: str | None = None,
        peer_group: str | None = None,
        sic_description: str | None = None,
    ) -> None:
        self._con.execute(
            """
            INSERT OR REPLACE INTO companies (ticker, cik, company_name, exchange, sic, sector, industry, peer_group, sic_description, active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, TRUE)
            """,
            [ticker, cik, name, exchange, sic, sector, industry, peer_group, sic_description],
        )

    _FILINGS_COLS = [
        "cik",
        "accession_number",
        "form",
        "filing_date",
        "report_date",
        "acceptance_datetime",
        "primary_document",
        "is_amendment",
        "filing_number",
    ]
    _FILINGS_CONFLICT_FIELDS = [
        "form",
        "filing_date",
        "report_date",
        "acceptance_datetime",
        "primary_document",
        "is_amendment",
        "filing_number",
    ]

    @staticmethod
    def _filings_norm(field: str, value: Any) -> Any:
        """Normalize a filings field for conflict comparison."""
        if value is None or (not isinstance(value, (list, tuple)) and pd.isna(value)):
            return None
        if field in ("filing_date", "report_date"):
            return str(value)[:10]
        if field == "acceptance_datetime":
            try:
                ts = pd.Timestamp(value)
                if ts.tzinfo is not None:
                    ts = ts.tz_convert("UTC").tz_localize(None)
                return ts.isoformat()
            except Exception:
                return str(value)
        if field == "is_amendment":
            return bool(value)
        return str(value)

    def insert_filings(self, cik: str, filings: list[dict[str, Any]]) -> dict[str, int]:
        """P5-T1 R7: strictly insert-if-absent.

        Rows whose (cik, accession_number) already exist are never overwritten;
        per-field disagreements are recorded in filings_conflicts. The split is
        computed in pandas space: filing registries are ~1-2K rows per company,
        so a Python-side diff is cheap, deterministic and avoids DuckDB
        INSERT..SELECT binder quirks.
        """
        if not filings:
            return {"inserted": 0, "conflicts": 0}
        df = pd.DataFrame(filings)
        df["cik"] = cik
        for col in self._FILINGS_COLS:
            if col not in df.columns:
                df[col] = None
        df = (
            df.sort_values("accession_number")
            .drop_duplicates(subset=["cik", "accession_number"], keep="first")
            .reset_index(drop=True)
        )

        accns = df["accession_number"].tolist()
        placeholders = ",".join("?" for _ in accns)
        existing = self._con.execute(
            f"SELECT {', '.join(self._FILINGS_COLS)} FROM filings "
            f"WHERE cik = ? AND accession_number IN ({placeholders})",
            [cik, *accns],
        ).fetchdf()
        existing_map = {r["accession_number"]: r for _, r in existing.iterrows()}

        new_df = df[~df["accession_number"].isin(existing_map)][self._FILINGS_COLS]
        conflict_rows: list[dict[str, Any]] = []
        for _, row in df.iterrows():
            old = existing_map.get(row["accession_number"])
            if old is None:
                continue
            for field in self._FILINGS_CONFLICT_FIELDS:
                old_v = self._filings_norm(field, old.get(field))
                new_v = self._filings_norm(field, row.get(field))
                if old_v != new_v:
                    conflict_rows.append(
                        {
                            "cik": cik,
                            "accession_number": row["accession_number"],
                            "field": field,
                            "existing_value": None if old_v is None else str(old_v),
                            "new_value": None if new_v is None else str(new_v),
                        }
                    )

        inserted = 0
        if not new_df.empty:
            self._con.register("filings_new_df", new_df)
            try:
                self._con.execute(
                    """
                    INSERT INTO filings
                    SELECT cik, accession_number, form, filing_date::DATE,
                           report_date::DATE, acceptance_datetime::TIMESTAMP,
                           primary_document, is_amendment, filing_number
                    FROM filings_new_df
                    """
                )
                inserted = len(new_df)
            finally:
                self._con.unregister("filings_new_df")

        conflicts = 0
        if conflict_rows:
            cdf = (
                pd.DataFrame(conflict_rows)
                .drop_duplicates(subset=["cik", "accession_number", "field", "existing_value", "new_value"])
                .reset_index(drop=True)
            )
            self._con.register("filings_conflicts_df", cdf)
            try:
                self._con.execute(
                    """
                    INSERT INTO filings_conflicts
                    SELECT cik, accession_number, field, existing_value,
                           new_value, now()::TIMESTAMP
                    FROM filings_conflicts_df
                    """
                )
                conflicts = len(cdf)
            finally:
                self._con.unregister("filings_conflicts_df")
        return {"inserted": inserted, "conflicts": conflicts}

    def record_fact_status(
        self,
        table_name: str,
        cik: str,
        identity_key: str,
        status: str,
        *,
        evidence: str | None = None,
        reason: str | None = None,
        recorded_at: Any = None,
    ) -> None:
        """P5-T7 R42/R45: append a fact-status record (insert-only; latest
        recorded_at wins at read time).

        R45: 'withdrawn' requires recorded explicit evidence + reason —
        omission alone never means withdrawal.
        """
        if status == "withdrawn" and not (evidence and reason):
            raise ValueError(
                "withdrawn status requires explicit evidence + reason (R45)")
        self._con.execute(
            "INSERT INTO fact_status (table_name, cik, identity_key, "
            "fact_status, evidence, reason, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [table_name, cik, identity_key, status, evidence, reason,
             recorded_at or pd.Timestamp.now()],
        )

    def withdrawn_identities(self, table_name: str) -> set[str]:
        """Latest-recorded status per identity; return the withdrawn set."""
        rows = self._con.execute(
            """
            SELECT identity_key, fact_status FROM (
                SELECT identity_key, fact_status,
                       row_number() OVER (PARTITION BY identity_key
                                          ORDER BY recorded_at DESC) rn
                FROM fact_status WHERE table_name = ?
            ) WHERE rn = 1 AND fact_status = 'withdrawn'
            """,
            [table_name],
        ).fetchall()
        return {r[0] for r in rows}

    def register_artifact(
        self,
        artifact_id: str,
        cik: str | None,
        endpoint: str,
        storage_key: str,
        sha256: str,
        *,
        retrieved_at: Any = None,
        sec_context: str | None = None,
        parser_version: str | None = None,
    ) -> bool:
        """P5-T7 R49: write-once artifact registration. Returns False when the
        storage_key already exists (no overwrite — original intact).

        Enforcement is DB-level: ``raw_artifacts.storage_key`` carries a
        UNIQUE constraint, so a concurrent registration racing past the
        existence check raises ConstraintException — translated to False.
        """
        exists = self._con.execute(
            "SELECT 1 FROM raw_artifacts WHERE storage_key = ?",
            [storage_key],
        ).fetchone()
        if exists:
            return False
        try:
            self._con.execute(
                "INSERT INTO raw_artifacts (artifact_id, cik, endpoint, "
                "retrieved_at, sec_context, sha256, storage_key, parser_version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [artifact_id, cik, endpoint, retrieved_at or pd.Timestamp.now(),
                 sec_context, sha256, storage_key, parser_version],
            )
        except duckdb.ConstraintException:
            return False
        return True

    def filing_count(self, cik: str) -> int:
        return int(
            self._con.execute(
                "SELECT COUNT(*) FROM filings WHERE cik = ?", [cik]
            ).fetchone()[0]
        )

    def insert_ingestion_log(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        df = pd.DataFrame(rows)
        self._con.register("log_df", df)
        self._con.execute(
            """
            INSERT INTO ingestion_log
            SELECT ticker, cik, stage, status, duration_seconds,
                   retrieved_at::TIMESTAMP, error
            FROM log_df
            """
        )
        self._con.unregister("log_df")

    # ---- P5-T5 fact identity (R31) ------------------------------------
    # Identity excludes `value` (D2). The taxonomy_or_concept slot for
    # normalized_facts is `concept|metric_name` (concept first — the us-gaap
    # tag — with metric_name retained so two canonical metrics sharing a
    # concept never collide); for raw_facts it is `taxonomy|concept`.
    # Content = the value payload (repr); scale/decimals are not modelled in
    # this schema (R33: values are already unit-normalized upstream).

    _FACT_DATE_COLS = ("start_date", "end_date", "instant_date", "filed")

    @staticmethod
    def _fact_idents(df: pd.DataFrame, slot: pd.Series) -> pd.Series:
        parts = [df["cik"].astype(str), slot]
        for c in ("unit", "accn", "fy", "fp", "form", "filed", "frame",
                  "start_date", "end_date", "instant_date"):
            parts.append(df[c].astype(str) if c in df.columns
                       else pd.Series("", index=df.index))
        return parts[0].str.cat(parts[1:], sep="", na_rep="")

    def _insert_facts_dedup(
        self,
        table: str,
        rows: list[dict[str, Any]],
        concept_slot: str,
        insert_cols: str,
    ) -> dict[str, int]:
        """Insert-if-absent on the R31 fact identity.

        Same identity + same content -> skipped. Same identity + different
        content -> fact_conflicts quarantine row, no insert, no overwrite.
        Incoming rows are sorted by identity first (R34: deterministic
        load order). Returns insertion stats.
        """
        stats = {"inserted": 0, "skipped_identical": 0, "conflicts": 0}
        if not rows:
            return stats
        try:
            self._con.execute("BEGIN TRANSACTION")
            stats = self._insert_facts_dedup_inner(
                table, rows, concept_slot, insert_cols, stats
            )
            self._con.execute("COMMIT")
        except Exception:
            self._con.execute("ROLLBACK")
            raise
        return stats

    def _insert_facts_dedup_inner(
        self,
        table: str,
        rows: list[dict[str, Any]],
        concept_slot: str,
        insert_cols: str,
        stats: dict[str, int],
    ) -> dict[str, int]:
        df = pd.DataFrame(rows)
        for col in self._FACT_DATE_COLS:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col], errors="coerce").dt.date

        def _col(name: str) -> pd.Series:
            return df[name] if name in df.columns else pd.Series("", index=df.index)
        if concept_slot == "normalized":
            slot = _col("concept").fillna("").astype(str) + "|" + _col("metric_name").fillna("").astype(str)
        else:
            slot = _col("taxonomy").fillna("").astype(str) + "|" + _col("concept").fillna("").astype(str)
        df["_ident"] = self._fact_idents(df, slot)
        df["_content"] = df["value"].map(
            lambda v: None if pd.isna(v) else repr(float(v))
        )
        df = df.sort_values("_ident", kind="stable")

        ciks = df["cik"].dropna().unique().tolist()
        placeholders = ", ".join(["?"] * len(ciks))
        existing = self._con.execute(
            f"SELECT cik, {self._existing_slot_cols(concept_slot)}, unit, accn, fy, fp, form, "
            "filed, frame, start_date, end_date, instant_date, value "
            f"FROM {table} WHERE cik IN ({placeholders})",
            ciks,
        ).fetchdf()

        known: dict[str, str] = {}
        if not existing.empty:
            for c in self._FACT_DATE_COLS:
                existing[c] = pd.to_datetime(existing[c], errors="coerce").dt.date
            e_slot = (
                existing["concept"].fillna("").astype(str) + "|" + existing["metric_name"].fillna("").astype(str)
                if concept_slot == "normalized"
                else existing["taxonomy"].fillna("").astype(str) + "|" + existing["concept"].fillna("").astype(str)
            )
            e_ident = self._fact_idents(existing, e_slot)
            e_content = existing["value"].map(
                lambda v: None if pd.isna(v) else repr(float(v))
            )
            for ident, content in zip(e_ident, e_content):
                known.setdefault(ident, content)

        keep_idx, conflicts = [], []
        for idx, ident, content, cik in zip(
            df.index, df["_ident"], df["_content"], df["cik"]
        ):
            if ident not in known:
                keep_idx.append(idx)
                known[ident] = content
            elif known[ident] == content:
                stats["skipped_identical"] += 1
            else:
                conflicts.append((cik, ident, known[ident], content))
                stats["conflicts"] += 1

        if conflicts:
            cdf = pd.DataFrame(conflicts, columns=["cik", "ident", "existing", "incoming"])
            cdf["table_name"] = table
            cdf["recorded_at"] = pd.Timestamp.now()
            self._con.register("conflict_df", cdf)
            self._con.execute(
                """
                INSERT INTO fact_conflicts
                    (table_name, cik, identity_hash, field, existing_value,
                     incoming_value, recorded_at)
                SELECT table_name, cik, md5(CAST(ident AS VARCHAR)), 'value',
                       CAST(existing AS VARCHAR), CAST(incoming AS VARCHAR),
                       recorded_at
                FROM conflict_df
                """
            )
            self._con.unregister("conflict_df")

        if keep_idx:
            ins = df.loc[keep_idx]
            self._con.register("facts_in_df", ins)
            self._con.execute(
                f"INSERT INTO {table} SELECT {insert_cols} FROM facts_in_df"
            )
            self._con.unregister("facts_in_df")
            stats["inserted"] = len(keep_idx)
        return stats

    @staticmethod
    def _existing_slot_cols(concept_slot: str) -> str:
        return "concept, metric_name" if concept_slot == "normalized" else "taxonomy, concept"

    def insert_normalized_facts(self, rows: list[dict[str, Any]]) -> dict[str, int]:
        return self._insert_facts_dedup(
            "normalized_facts", rows, "normalized",
            "cik, ticker, metric_name, concept, unit, value, "
            "start_date, end_date, instant_date, fy, fp, form, filed, frame, accn",
        )

    def insert_raw_facts(self, rows: list[dict[str, Any]]) -> dict[str, int]:
        return self._insert_facts_dedup(
            "raw_facts", rows, "raw",
            "cik, ticker, taxonomy, concept, unit, value, "
            "start_date, end_date, instant_date, fy, fp, form, filed, frame, accn",
        )

    def execute(self, sql: str, params: list[Any] | None = None) -> Any:
        return self._con.execute(sql, params or [])

    def query_df(self, sql: str, params: list[Any] | None = None) -> pd.DataFrame:
        return self._con.execute(sql, params or []).fetchdf()

    def store_historical_scores(
        self, historical: pd.DataFrame, run_id: str | None = None
    ) -> None:
        """Persist historical reconstruction results into historical_scores.

        Uses an explicit column list (NOT SELECT *) to prevent silent column
        mismatches if DataFrame ordering changes. Clears existing rows for the
        snapshot dates being inserted — scoped to the producing run so
        superseded runs keep their rows (P5-T4b R20/R23).
        """
        if historical.empty:
            return
        df = historical.copy()
        df["run_id"] = run_id
        if "snapshot_date" in df.columns:
            df["snapshot_date"] = pd.to_datetime(df["snapshot_date"], errors="coerce").dt.date

        # Clear existing rows for the snapshot dates being inserted —
        # P3.7: version-scoped; P5-T4b: also run-scoped (multi-run coexistence).
        dates = df["snapshot_date"].unique().tolist()
        placeholders = ", ".join(["?"] * len(dates))
        versions = df["methodology_version"].unique().tolist()
        self._con.execute(
            f"DELETE FROM historical_scores WHERE snapshot_date IN "
            f"({placeholders}) AND methodology_version = ? "
            f"AND run_id IS NOT DISTINCT FROM ?",
            [*map(str, dates), str(versions[0]), run_id],
        )
        if "score_type" not in df.columns:
            df["score_type"] = "comparability"
        if "membership_label" not in df.columns:
            df["membership_label"] = None
        for col in ("composite_score", "growth_score", "profitability_score",
                    "cash_generation_score", "balance_sheet_score",
                    "shareholder_quality_score", "stability_score",
                    "data_quality_score", "snapshot_observation_count"):
            if col not in df.columns:
                df[col] = None
        self._con.register("historical_df", df)
        self._con.execute(
            """
            INSERT INTO historical_scores (
                ticker, snapshot_date, methodology_version,
                composite_score, growth_score, profitability_score,
                cash_generation_score, balance_sheet_score,
                shareholder_quality_score, stability_score,
                data_quality_score, snapshot_observation_count, run_id,
                score_type, membership_label
            )
            SELECT
                ticker, snapshot_date, methodology_version,
                composite_score, growth_score, profitability_score,
                cash_generation_score, balance_sheet_score,
                shareholder_quality_score, stability_score,
                data_quality_score, snapshot_observation_count, run_id,
                score_type, membership_label
            FROM historical_df
            """
        )
        self._con.unregister("historical_df")

    # P5-T4a R18: tables whose deletion requires an explicit operator command.
    _RETENTION_ALLOWED_TABLES = {
        "fundamental_metrics",
        "ranking_results",
        "historical_scores",
        "ingestion_log",
        "filings_conflicts",
    }
    # R18: fact deletion is prohibited until run manifests / dependency
    # records exist (T4b) — retained runs must keep the fact history needed
    # to reproduce them.
    _RETENTION_PROHIBITED_TABLES = {"raw_facts", "normalized_facts"}

    def preview_retention(self, table: str, where_sql: str) -> pd.DataFrame:
        """Operator preview: rows an intentional retention deletion would hit."""
        if table not in self._RETENTION_ALLOWED_TABLES | self._RETENTION_PROHIBITED_TABLES:
            raise ValueError(f"retention not supported for table {table!r}")
        return self._con.execute(
            f"SELECT * FROM {table} WHERE {where_sql}"
        ).fetchdf()

    def execute_retention(
        self,
        table: str,
        where_sql: str,
        *,
        confirm: str = "",
        note: str = "",
    ) -> int:
        """Explicit, logged, operator-only deletion (P5-T4a R18).

        - Refuses fact tables outright while run manifests are absent.
        - Requires confirm="DELETE" — an operator acknowledgement, never a
          silent pipeline action.
        - Writes every deletion to deletion_log (rows affected + predicate +
          note), which itself is never auto-deleted.
        """
        if table in self._RETENTION_PROHIBITED_TABLES:
            raise RuntimeError(
                f"deletion from {table} is prohibited until run manifests exist "
                "(P5-T4a R18: facts needed by legacy outputs must be retained)"
            )
        if table not in self._RETENTION_ALLOWED_TABLES:
            raise ValueError(f"retention not supported for table {table!r}")
        if confirm != "DELETE":
            raise PermissionError(
                "intentional deletion requires confirm='DELETE' "
                "(P5-T4a R18: deletions are explicit operator actions)"
            )
        affected = self._con.execute(
            f"SELECT COUNT(*) FROM {table} WHERE {where_sql}"
        ).fetchone()[0]
        self._con.execute(
            "INSERT INTO deletion_log (table_name, predicate, rows_affected, operator_note) "
            "VALUES (?, ?, ?, ?)",
            [table, where_sql, int(affected), note],
        )
        if affected:
            self._con.execute(f"DELETE FROM {table} WHERE {where_sql}")
        return int(affected)

    def migration_lock(self):
        """Exclusive single-writer guard for migration windows (P5-T4a R21).

        No concurrent pipeline/ranking/housekeeping mutations may run while a
        migration holds this lock. Implemented as an O_EXCL lock file beside
        the database; raises if already held.
        """
        import contextlib
        import os

        lock_path = self.database_path.with_suffix(".migration.lock")
        fd = None

        @contextlib.contextmanager
        def _hold():
            nonlocal fd
            try:
                fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
            except FileExistsError as exc:
                raise RuntimeError(
                    f"migration lock already held: {lock_path}"
                ) from exc
            try:
                yield
            finally:
                if fd is not None:
                    os.close(fd)
                try:
                    lock_path.unlink()
                except FileNotFoundError:
                    pass

        return _hold()

    def compact(self) -> None:
        """Checkpoint and rewrite the database file to reclaim freed space."""
        if not self._con:
            return
        self._con.execute("CHECKPOINT")
        self._con.close()
        self._con = None

        temp_path = self.database_path.with_suffix(".compact.duckdb")
        if temp_path.exists():
            temp_path.unlink()

        source = str(self.database_path)
        logger.info("Compacting database: %s -> %s", source, temp_path)
        conn = duckdb.connect(":memory:")
        try:
            conn.execute(f"ATTACH '{source}' AS src (READ_ONLY)")
            conn.execute(f"ATTACH '{temp_path}' AS dst")
            conn.execute("COPY FROM DATABASE src TO dst")
            conn.close()
        except Exception:
            conn.close()
            if temp_path.exists():
                temp_path.unlink()
            raise

        # Swap files
        try:
            self.database_path.unlink()
        except FileNotFoundError:
            pass
        temp_path.rename(self.database_path)

    def housekeep(self) -> None:
        """Compact the database file only.

        P5-T4a R17: housekeeping never deletes historical outputs
        (facts/metrics/rankings/scores). All deletions go through
        execute_retention() as explicit, logged operator actions.
        """
        self.compact()

    def close(self) -> None:
        if self._con is not None:
            self._con.close()
            self._con = None
