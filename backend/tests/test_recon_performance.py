from pathlib import Path
from time import perf_counter

from app.engine.duckdb_manager import read_parquet_page
from app.engine.recon_engine import run_reconciliation


def _generate_200k_csv_pair(
    src_path: Path,
    tgt_path: Path,
    *,
    num_keys: int = 200_000,
    mismatch_every: int = 20,
    include_dups_and_orphans: bool = True,
) -> dict[str, int]:
    """Generate two large CSV files quickly in buffered batches."""
    expected_mismatches = 0
    expected_src_dups = 0
    expected_tgt_dups = 0
    expected_src_orphans = 0
    expected_tgt_orphans = 0

    src_lines = ["id,code,region,amount,note\n"]
    tgt_lines = ["id,code,region,amount,note\n"]

    for i in range(1, num_keys + 1):
        code = f"K-{i:06d}"
        region = "APAC" if i % 2 == 0 else "EMEA"
        amt = f"{100 + (i % 500)}.25"
        note = "" if i % 100 == 0 else f"memo-{i % 50}"

        if include_dups_and_orphans and i in (10, 20):
            # Source orphan only
            src_lines.append(f"{i},{code},{region},{amt},{note}\n")
            expected_src_orphans += 1
            continue
        if include_dups_and_orphans and i in (30, 40):
            # Target orphan only
            tgt_lines.append(f"{i},{code},{region},{amt},{note}\n")
            expected_tgt_orphans += 1
            continue

        src_lines.append(f"{i},{code},{region},{amt},{note}\n")
        if include_dups_and_orphans and i == 50:
            src_lines.append(f"{i},{code},{region},{amt},{note}\n")
            expected_src_dups += 1

        if i % mismatch_every == 0:
            tgt_amt = f"{200 + (i % 500)}.99"
            tgt_lines.append(f"{i},{code},AMER,{tgt_amt},{note}\n")
            expected_mismatches += 1
        else:
            tgt_lines.append(f"{i},{code},{region},{amt},{note}\n")

        if include_dups_and_orphans and i == 60:
            tgt_lines.append(f"{i},{code},{region},{amt},{note}\n")
            expected_tgt_dups += 1

    src_path.write_text("".join(src_lines), encoding="utf-8")
    tgt_path.write_text("".join(tgt_lines), encoding="utf-8")

    return {
        "mismatches": expected_mismatches,
        "src_dups": expected_src_dups,
        "tgt_dups": expected_tgt_dups,
        "src_orphans": expected_src_orphans,
        "tgt_orphans": expected_tgt_orphans,
    }


def test_recon_200k_chaos_benchmark_under_10s(tmp_path: Path) -> None:
    src_csv = tmp_path / "bench_src_200k.csv"
    tgt_csv = tmp_path / "bench_tgt_200k.csv"
    ev_dir = tmp_path / "ev_200k_chaos"

    exp = _generate_200k_csv_pair(src_csv, tgt_csv, num_keys=200_000, mismatch_every=20, include_dups_and_orphans=True)

    t0 = perf_counter()
    res = run_reconciliation(
        source_spec={"connector_type": "csv_txt", "config": {"file_path": str(src_csv), "delimiter": ",", "has_header": True}},
        target_spec={"connector_type": "csv_txt", "config": {"file_path": str(tgt_csv), "delimiter": ",", "has_header": True}},
        config={
            "primary_keys": ["id"],
            "column_mappings": [
                {"source_col": "code", "target_col": "code"},
                {"source_col": "region", "target_col": "region"},
                {"source_col": "amount", "target_col": "amount", "tolerance": 0.01},
                {"source_col": "note", "target_col": "note"},
            ],
            "validations": {"count": True, "unique": True, "duplicates": True, "orphans": True, "mismatch": True, "null": True},
        },
        evidence_dir=ev_dir,
        extra_allowed_roots=[tmp_path],
    )
    elapsed = perf_counter() - t0
    metrics = res["summary_metrics"]
    timings = metrics.get("stage_timings_ms")
    print(f"\n[200k Chaos Benchmark] elapsed={elapsed:.3f}s stage_timings_ms={timings}")

    assert timings is not None
    for key in ("load_ms", "count_unique_null_ms", "duplicates_ms", "orphans_ms", "mismatch_ms", "total_ms"):
        assert key in timings

    assert res["status"] == "FAIL"
    assert metrics["source_duplicate_keys"] == exp["src_dups"]
    assert metrics["target_duplicate_keys"] == exp["tgt_dups"]
    assert metrics["source_orphan_count"] == exp["src_orphans"]
    assert metrics["target_orphan_count"] == exp["tgt_orphans"]
    assert metrics["mismatched_key_count"] == exp["mismatches"]
    assert metrics["column_mismatch_counts"]["region"] == exp["mismatches"]
    assert metrics["column_mismatch_counts"]["amount"] == exp["mismatches"]
    assert metrics["null_summary"]["note"]["source_nulls"] == 2000
    assert elapsed < 10.0


def test_recon_200k_heavy_50pct_mismatch_benchmark_under_10s(tmp_path: Path) -> None:
    src_csv = tmp_path / "bench_src_50pct.csv"
    tgt_csv = tmp_path / "bench_tgt_50pct.csv"
    ev_dir = tmp_path / "ev_200k_50pct"

    # 50% mismatch -> 100,000 mismatched rows written purely in DuckDB SQL
    exp = _generate_200k_csv_pair(src_csv, tgt_csv, num_keys=200_000, mismatch_every=2, include_dups_and_orphans=False)
    assert exp["mismatches"] == 100_000

    t0 = perf_counter()
    res = run_reconciliation(
        source_spec={"connector_type": "csv_txt", "config": {"file_path": str(src_csv), "delimiter": ",", "has_header": True}},
        target_spec={"connector_type": "csv_txt", "config": {"file_path": str(tgt_csv), "delimiter": ",", "has_header": True}},
        config={
            "primary_keys": ["id"],
            "column_mappings": [
                {"source_col": "code", "target_col": "code"},
                {"source_col": "region", "target_col": "region"},
                {"source_col": "amount", "target_col": "amount"},
                {"source_col": "note", "target_col": "note"},
            ],
            "validations": {"count": True, "unique": True, "duplicates": True, "orphans": True, "mismatch": True, "null": True},
        },
        evidence_dir=ev_dir,
        extra_allowed_roots=[tmp_path],
    )
    elapsed = perf_counter() - t0
    metrics = res["summary_metrics"]
    timings = metrics.get("stage_timings_ms")
    print(f"\n[200k 50%-Mismatch Benchmark] elapsed={elapsed:.3f}s stage_timings_ms={timings}")

    assert timings is not None
    assert metrics["mismatched_key_count"] == 100_000
    assert metrics["exact_match_count"] == 100_000
    assert metrics["column_mismatch_counts"]["region"] == 100_000
    assert metrics["column_mismatch_counts"]["amount"] == 100_000

    mm_page = read_parquet_page(ev_dir, "mismatches", offset=0, limit=5, allowed_root=tmp_path)
    assert mm_page["total_rows"] == 100_000
    assert elapsed < 10.0


def test_guardrails_pk_equality_and_within_tolerance_exact_match(tmp_path: Path) -> None:
    import inspect
    from app.engine import recon_engine

    # Guardrail 1: Verify recon_engine enforces exact PK equality alongside _pk_hash on joins
    src_code = inspect.getsource(recon_engine.run_reconciliation)
    assert "_pk_hash = t._pk_hash" in src_code
    assert "IS NOT DISTINCT FROM t." in src_code

    # Guardrail 2: Rows within tolerance are excluded from mismatches.parquet & counted as exact matches
    src_csv = tmp_path / "tol_src.csv"
    tgt_csv = tmp_path / "tol_tgt.csv"
    ev_dir = tmp_path / "ev_tol_guard"

    src_csv.write_text(
        "tenant,id,amount,note\n"
        "T1,1,100.000,same\n"   # within tolerance 0.01 vs 100.009 -> exact match!
        "T1,2,200.000,same\n"   # outside tolerance 0.01 vs 200.05 -> mismatch!
        "T1,3,300.000,same\n",  # exact match
        encoding="utf-8",
    )
    tgt_csv.write_text(
        "tenant,id,amount,note\n"
        "T1,1,100.009,same\n"
        "T1,2,200.050,same\n"
        "T1,3,300.000,same\n",
        encoding="utf-8",
    )

    res = run_reconciliation(
        source_spec={"connector_type": "csv_txt", "config": {"file_path": str(src_csv), "delimiter": ",", "has_header": True}},
        target_spec={"connector_type": "csv_txt", "config": {"file_path": str(tgt_csv), "delimiter": ",", "has_header": True}},
        config={
            "primary_keys": ["tenant", "id"],
            "column_mappings": [
                {"source_col": "amount", "target_col": "amount", "tolerance": 0.01},
                {"source_col": "note", "target_col": "note"},
            ],
        },
        evidence_dir=ev_dir,
        extra_allowed_roots=[tmp_path],
    )
    metrics = res["summary_metrics"]
    assert res["status"] == "FAIL"
    assert metrics["exact_match_count"] == 2
    assert metrics["mismatched_key_count"] == 1
    assert metrics["column_mismatch_counts"] == {"amount": 1, "note": 0}

    mm_page = read_parquet_page(ev_dir, "mismatches", offset=0, limit=10, allowed_root=tmp_path)
    assert mm_page["total_rows"] == 1
    assert '"id": "2"' in mm_page["rows"][0]["primary_key"] or '"id":"2"' in mm_page["rows"][0]["primary_key"]
