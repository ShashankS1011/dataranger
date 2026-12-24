"""Read a patrol's own three tables straight from a SQLite file. Read-only: SELECT statements, nothing else.

SQLite ships with Python, so there is nothing to install. The file is opened through a
`file:...?mode=ro` URI, so the connection itself cannot write and the file is byte-identical after a
patrol, whatever the caller's user may do to it elsewhere.
"""
from __future__ import annotations

import sqlite3
from datetime import date as _date
from pathlib import Path

import duckdb
import pandas as pd

from . import sql


def _read_only_uri(path: str) -> str:
    """A read-only SQLite URI for `path`.

    A space, `#` or `?` in the path ends a URI or starts its query, so each one is escaped: a file in
    "a folder #1" opens like any other, and `mode=ro` is still the last thing in the URI.
    """
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_file():
        raise ValueError(f"no SQLite file at {path}")
    quoted = (resolved.as_posix()
              .replace("%", "%25").replace("?", "%3f").replace("#", "%23").replace(" ", "%20"))
    return f"file:{quoted}?mode=ro"


def from_sqlite(path: str, table: str, ref_table: str, manifest_table: str, mapping,
                days: int | None = None):
    """Read facts, reference keys and control totals straight from a SQLite file, as `from_postgres` does.

    `days` is pushed into the facts and control-totals SELECTs by `sql.build_queries` with the sqlite
    dialect, so nothing is read whole and filtered afterwards.
    """
    queries = sql.build_queries(table, ref_table, manifest_table, mapping, days, dialect="sqlite")
    try:
        connection = sqlite3.connect(_read_only_uri(path), uri=True)
    except sqlite3.Error as e:
        raise ValueError(f"cannot open the SQLite file {path} read-only: {e}") from e
    try:
        facts, refs, manifest = (pd.read_sql_query(query, connection) for query in queries)
    except sqlite3.Error as e:
        raise ValueError(f"cannot read the SQLite file {path}: {e}") from e
    finally:
        connection.close()
    return sql.normalize(facts, refs, manifest, mapping)


def totals_from_sqlite(path: str, table: str, date: str = "txn_date", segment: str = "channel",
                       amount: str = "amount", key: str | None = None, min_max: bool = False,
                       distinct: tuple[str, ...] | list[str] = (), days: int | None = None,
                       today: _date | None = None) -> pd.DataFrame:
    """Compute control totals from a SQLite table read-only, matching the DuckDB and file sources.

    Only the requested columns are selected, `--days` is pushed into the SELECT with the SQLite ISO
    string cutoff, and the fetched rows are aggregated through `totals.control_totals` so validation
    and optional measures (`--key`, `--extras min_max`, `--distinct`) match the file source exactly.
    """
    from ..totals import _ident, control_totals

    rel = sql.relation(table, "source table")
    since = sql.cutoff(days, today)
    wanted = [(date, "--date"), (segment, "--segment"), (amount, "--amount")] \
        + ([(key, "--key")] if key else []) \
        + [(name, "--distinct") for name in distinct]
    try:
        connection = sqlite3.connect(_read_only_uri(path), uri=True)
    except sqlite3.Error as e:
        raise ValueError(f"cannot open the SQLite file {path} read-only: {e}") from e
    try:
        columns = pd.read_sql_query(f"select * from {rel} limit 0", connection).columns.tolist()
        missing = [f"{name!r} ({flag})" for name, flag in wanted if name not in columns]
        if missing:
            raise ValueError(
                f"the source table has no column {', '.join(missing)}; columns are: {', '.join(map(str, columns))}"
            )
        selected = list(dict.fromkeys(_ident(name) for name, _ in wanted))
        where = f" where {_ident(date)} >= '{since.isoformat()}'" if since else ""
        frame = pd.read_sql_query(f"select {', '.join(selected)} from {rel}{where}", connection)
    except (sqlite3.Error, pd.errors.DatabaseError) as e:
        raise ValueError(f"cannot read the SQLite file {path}: {e}") from e
    finally:
        connection.close()
    con = duckdb.connect()
    try:
        con.register("dataranger_facts", frame)
        return control_totals(con, '"dataranger_facts"', date, segment, amount, key, min_max, distinct)
    finally:
        con.close()
