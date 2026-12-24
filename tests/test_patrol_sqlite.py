import sqlite3
from datetime import date, timedelta

import pandas as pd
import pytest

from dataranger.bench import generate, inject
from dataranger.cli import main
from dataranger.connectors import sql
from dataranger.patrol import Mapping


def _sqlite_case(tmp_path, seed=21, n_days=40):
    """The demo warehouse written to a SQLite file: facts, customers and control totals."""
    case = inject(generate(seed, "small", n_days=n_days))
    db = tmp_path / "warehouse.db"
    con = sqlite3.connect(db)
    try:
        for name, frame in (("facts", case.warehouse["transactions"]),
                            ("customers", case.warehouse["customers"]),
                            ("manifest", case.manifest)):
            frame.to_sql(name, con, index=False)
    finally:
        con.close()
    return case, db


def test_cli_patrol_reads_a_sqlite_file(tmp_path, capsys):
    _, db = _sqlite_case(tmp_path)
    out = tmp_path / "rep"
    assert main(["patrol", "--sqlite", str(db), "--table", "facts", "--ref-table", "customers",
                 "--manifest-table", "manifest", "--category", "category",
                 "--skip-metadata-check", "--out", str(out)]) == 0
    assert "fixed" in capsys.readouterr().out
    assert (out / "dashboard.html").exists()
    assert (out / "audit.jsonl").exists()


def test_sqlite_source_leaves_the_file_byte_identical(tmp_path):
    _, db = _sqlite_case(tmp_path, seed=22)
    before = db.read_bytes()
    assert main(["patrol", "--sqlite", str(db), "--table", "facts", "--ref-table", "customers",
                 "--manifest-table", "manifest", "--skip-metadata-check",
                 "--out", str(tmp_path / "rep")]) == 0
    assert db.read_bytes() == before


def test_sqlite_days_cutoff_filters_facts_and_control_totals(tmp_path):
    from dataranger.connectors.sqlite import from_sqlite

    case, db = _sqlite_case(tmp_path, seed=23)
    mp = Mapping(category="category")
    facts, refs, man = from_sqlite(str(db), "facts", "customers", "manifest", mp, days=7)
    since = sql.cutoff(7)
    expected_facts = case.warehouse["transactions"][
        pd.to_datetime(case.warehouse["transactions"]["txn_date"]).dt.date >= since]
    expected_man = case.manifest[pd.to_datetime(case.manifest["txn_date"]).dt.date >= since]
    assert len(facts) == len(expected_facts)
    assert len(man) == len(expected_man)
    assert len(refs) == len(case.warehouse["customers"])


def test_sqlite_path_with_a_space_and_a_hash(tmp_path):
    folder = tmp_path / "a folder #1"
    folder.mkdir()
    _, db = _sqlite_case(folder, seed=24)
    assert main(["patrol", "--sqlite", str(db), "--table", "facts", "--ref-table", "customers",
                 "--manifest-table", "manifest", "--skip-metadata-check",
                 "--out", str(tmp_path / "rep")]) == 0


def test_totals_from_sqlite_matches_file_source_and_patrol_accepts_it(tmp_path):
    case, db = _sqlite_case(tmp_path, seed=25)
    raw = case.source["transactions"]
    raw_csv = tmp_path / "raw.csv"
    raw.to_csv(raw_csv, index=False)
    con = sqlite3.connect(db)
    try:
        raw.to_sql("raw_transactions", con, index=False)
    finally:
        con.close()

    before = db.read_bytes()
    out_sqlite = tmp_path / "totals_sqlite.csv"
    out_file = tmp_path / "totals_file.csv"
    assert main(["totals", "--sqlite", str(db), "--table", "raw_transactions", "--out", str(out_sqlite)]) == 0
    assert main(["totals", "--facts-file", str(raw_csv), "--out", str(out_file)]) == 0
    assert db.read_bytes() == before

    pd.testing.assert_frame_equal(pd.read_csv(out_sqlite), pd.read_csv(out_file), check_dtype=False)

    facts_csv = tmp_path / "facts.csv"
    customers_csv = tmp_path / "customers.csv"
    case.warehouse["transactions"].to_csv(facts_csv, index=False)
    case.warehouse["customers"].to_csv(customers_csv, index=False)
    assert main(["patrol", "--facts-file", str(facts_csv), "--ref-file", str(customers_csv),
                 "--manifest-file", str(out_sqlite), "--skip-metadata-check",
                 "--out", str(tmp_path / "rep")]) == 0
    assert (tmp_path / "rep" / "dashboard.html").exists()


def test_totals_from_sqlite_supports_key_extras_distinct_and_matches_file(tmp_path):
    case = inject(generate(26, "small", n_days=40))
    raw = case.source["transactions"]
    raw_csv = tmp_path / "raw.csv"
    raw.to_csv(raw_csv, index=False)
    db = tmp_path / "source.db"
    con = sqlite3.connect(db)
    try:
        raw.to_sql("raw_transactions", con, index=False)
    finally:
        con.close()

    out_sqlite = tmp_path / "totals_sqlite.csv"
    out_file = tmp_path / "totals_file.csv"
    common = ["--key", "txn_id", "--extras", "hash_total,min_max", "--distinct", "customer_id"]
    assert main(["totals", "--sqlite", str(db), "--table", "raw_transactions", *common, "--out", str(out_sqlite)]) == 0
    assert main(["totals", "--facts-file", str(raw_csv), *common, "--out", str(out_file)]) == 0

    df_sqlite = pd.read_csv(out_sqlite)
    df_file = pd.read_csv(out_file)
    for col in ("hash_total", "min_amount", "max_amount", "distinct_customer_id"):
        assert col in df_sqlite.columns
    pd.testing.assert_frame_equal(df_sqlite, df_file, check_dtype=False)


def test_totals_from_sqlite_respects_days_window(tmp_path):
    today = date.today()
    since = sql.cutoff(7, today)
    db = tmp_path / "window.db"
    con = sqlite3.connect(db)
    try:
        con.execute("create table facts (txn_date text, channel text, amount real)")
        con.executemany("insert into facts values (?, ?, ?)", [
            (today.isoformat(), "card", 20.0),
            (since.isoformat(), "wire", 15.0),
            ((since - timedelta(days=1)).isoformat(), "card", 10.0),
            ((today - timedelta(days=30)).isoformat(), "card", 5.0),
        ])
        con.commit()
    finally:
        con.close()
    out = tmp_path / "totals_recent.csv"
    assert main(["totals", "--sqlite", str(db), "--table", "facts", "--days", "7", "--out", str(out)]) == 0
    built = pd.read_csv(out)
    assert sorted(pd.to_datetime(built["txn_date"]).dt.date.unique()) == [since, today]
    assert built.loc[built["channel"] == "*", "amount"].sum() == 35.0


def test_totals_from_sqlite_handles_spaced_column_names(tmp_path):
    db = tmp_path / "spaced.db"
    con = sqlite3.connect(db)
    try:
        con.execute('create table payments (booked_at text, "pay channel" text, value real)')
        con.executemany("insert into payments values (?, ?, ?)", [
            ("2026-11-01 08:00", "card", 10.0),
            ("2026-11-01 12:00", "wire", 25.0),
            ("2026-11-02 09:00", None, 5.0),
        ])
        con.commit()
    finally:
        con.close()
    out = tmp_path / "totals.csv"
    assert main(["totals", "--sqlite", str(db), "--table", "payments",
                 "--date", "booked_at", "--segment", "pay channel", "--amount", "value",
                 "--out", str(out)]) == 0
    df = pd.read_csv(out)
    assert list(df.columns) == ["booked_at", "pay channel", "n", "amount"]
    assert list(df["pay channel"]) == ["*", "card", "wire", "*"]
    assert list(df["amount"]) == [35.0, 10.0, 25.0, 5.0]


def test_totals_from_sqlite_rejects_bad_arguments(tmp_path):
    _, db = _sqlite_case(tmp_path, seed=28)
    with pytest.raises(SystemExit) as exc:
        main(["totals", "--sqlite", str(db), "--out", str(tmp_path / "t.csv")])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        main(["totals", "--sqlite", str(db), "--table", "facts", "--out-table", "out_totals"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        main(["totals", "--sqlite", str(db), "--table", "missing_table", "--out", str(tmp_path / "t.csv")])
    assert "cannot read the SQLite file" in str(exc.value)
    with pytest.raises(SystemExit) as exc:
        main(["totals", "--sqlite", str(db), "--table", "facts", "--key", "no_such_col", "--out", str(tmp_path / "t.csv")])
    assert "no column 'no_such_col'" in str(exc.value)
