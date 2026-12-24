# SQLite integration

```bash
dataranger patrol --sqlite shop.db --table transactions --ref-table customers \
    --manifest-table control_totals --key txn_id --reference customer_id \
    --date txn_date --segment channel --amount amount --days 45
```

`sqlite3` ships with Python, so there is nothing to install. DataRanger runs three `SELECT` statements and nothing else, selects only the mapped columns, and pushes `--days` into the facts and control-totals queries.

## Read-only, and the file stays byte-identical

The file is opened through a `file:...?mode=ro` URI, so the connection cannot write. A patrol leaves the file exactly as it was; a test reads the file's bytes before and after and compares them.

A path with a space, a `#` or a `?` works: those characters end a URI or start its query, so they are escaped before the `mode=ro` parameter is added.

## The window and the tables

`--days` is pushed into the facts and control-totals queries as ``where <date column> >= '2026-01-02'``, a plain string literal. SQLite has no `::` cast and does not accept the `DATE '...'` form, so it gets its own literal rather than the Postgres or MySQL one. Dates stored as ISO `YYYY-MM-DD` text compare correctly with that literal, which is how SQLite stores a `date` column by default.

Table and column names are used as given, without quoting, so a table called `transactions` and a column called `key` both work; a name that needs quoting can be given with its quotes. A missing table or column fails with SQLite's own message on one line, such as `SQLite query failed: no such table: transactions`.

## What is different from the other sources

There is no comment-based metadata reader for SQLite, so the metadata check that `--db` and `--snowflake` run is skipped on this path, as it is for Postgres and MySQL.

This source reads a SQLite file where it is. It does not attach a DuckDB database to it, and `--db` still means a DuckDB file: passing a SQLite file to `--db` fails with DuckDB's own error.

## Building control totals from SQLite

```bash
dataranger totals --sqlite shop.db --table raw_transactions --out control_totals.csv
```

`totals --sqlite` opens the database read-only through the same `file:...?mode=ro` URI, selects only the needed columns, and writes the same control-total layout (`date`, `segment`, `n`, `amount`, with `*` whole-day rows) as `--facts-file` and `--db`. It supports `--key`, `--extras` (`hash_total`, `min_max`), `--distinct`, and `--days` (pushed into the SQLite `SELECT` as an ISO string cutoff). Because SQLite is never written to, use `--out PATH` rather than `--out-table`.

## Tests

The tests create a temporary SQLite file with the tables and run both `patrol` and `totals` against it, so they need no server and no extra dependency. They cover a patrol end to end, `totals --sqlite` matching `--facts-file` (including `--key`, `--extras`, `--distinct`, and `--days`), spaced column names, argument validation, a path with a space and a `#`, and the file being byte-identical afterwards.

```bash
pytest -q tests/test_patrol_sqlite.py
```
