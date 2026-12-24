# Exit codes and report files

Reference for the process exit codes returned by `dataranger` and the files written to the report folder (`dataranger-report/` by default for `patrol`, `dataranger-demo/` by default for `demo`, or the path passed to `--out`).

## Exit codes

| Code | Meaning | When it happens | Example command |
| --- | --- | --- | --- |
| `0` | Success | `patrol` finished with no escalated incidents, or without `--fail-on-escalate`. Also returned on success by `demo`, `totals`, `calibrate`, `bench`, `note`, `plan`, and `mcp`. | `dataranger demo` |
| `1` | Runtime or input error | Missing or unreadable input files, missing mapped columns, empty facts table, invalid `--labels` file in `calibrate`, `totals` trailer mismatch/error, or invalid `note` arguments. | `dataranger patrol --facts-file missing.csv --ref-file customers.csv --manifest-file control_totals.csv` |
| `2` | Escalation gate triggered | `patrol --fail-on-escalate` when one or more incidents have `decision == "escalate"` (report files are still written before exiting). | `dataranger patrol --facts-file payments.csv --ref-file customers.csv --manifest-file control_totals.csv --key payment_id --reference customer_id --date booking_date --segment channel --amount amount --fail-on-escalate` |
| `2` | CLI usage error | Invalid CLI flags or missing required arguments from `argparse` (no report or JSON summary is printed to `stdout`). | `dataranger patrol --unknown-flag` |

!!! note "Webhook notifications"
    If `--notify-webhook` (or `DATARANGER_WEBHOOK`) fails to post, `dataranger` prints a note to `stderr` and keeps the patrol's exit code (`0` or `2`).

### Handling exit codes in CI

```bash
set +e
summary=$(dataranger patrol --dbt-model fct_payments --days 7 --json --fail-on-escalate --out patrol-report)
rc=$?
set -e

case "$rc" in
  0) echo "Patrol clean or all incidents auto-fixed." ;;
  2)
    if [ -n "$summary" ]; then
      echo "Patrol found escalated incidents; inspect patrol-report/dashboard.html."
      echo "$summary"
    else
      echo "CLI usage error (for example, a mistyped flag)."
      exit "$rc"
    fi
    ;;
  *) echo "Patrol failed with runtime/input error ($rc)." ; exit "$rc" ;;
esac
```

## Report files

By default, `patrol` writes its outputs to `dataranger-report/` and `demo` writes to `dataranger-demo/` (override either with `--out DIR`). Input tables are never modified in place.

| File | When written | Contents |
| --- | --- | --- |
| `dashboard.html` | Always (`patrol`, `demo`) | Self-contained HTML morning report showing detected incidents, candidate repairs, verification against control totals, and escalations. |
| `audit.jsonl` | Always (`patrol`, `demo`) | One JSON line per incident with evidence, candidate fixes, and the chosen decision. Used by `dataranger calibrate --audit` and MCP inspection tools. |
| `incidents.csv` | Always (`patrol`, `demo`) | One row per incident for spreadsheets and scripts. Columns: `partition`, `problems`, `decision`, `action`, `tier`, `residual`, plus `runbook` when `--runbooks` is passed. Whole-table incidents use `(whole table)` as `partition`. |
| `fixed_version.csv` | When a verified fix is produced | A copy of the table with verified repairs applied, for review or downstream loading. |
| `metadata.csv` | When metadata checks run | Column-level metadata/definition coverage and check results. |
| `resolutions.jsonl` | Appended by `dataranger note` | One JSON line per recorded human resolution (`partition`, `decision`, `checked`, `timestamp`). |

### Markdown job summary (`--summary-md`)

Pass `--summary-md FILE` to `dataranger patrol` to append a concise Markdown summary (for example, `$GITHUB_STEP_SUMMARY` in GitHub Actions) alongside the report folder.

### JUnit XML report (`--junit-out`)

Pass `--junit-out FILE` to `dataranger patrol` to write a JUnit XML report to that file, for CI systems that show test results. The file holds one test case per incident: a failure when an incident needs a person, a pass when it was fixed or checked and left alone, and a skipped case when it is still waiting on late data. A clean patrol writes one passing case. The option does not change the exit code.

## Control totals from SQLite

Build control totals directly from a SQLite table (read-only) without exporting it first:

```bash
dataranger totals --sqlite shop.db --table raw_transactions --out control_totals.csv
```

Supports `--date`, `--segment`, `--amount`, `--key`, `--extras`, `--distinct`, and `--days`. Use `--out PATH`; `--out-table` is only for `--db` (DuckDB). See [SQLite integration](sqlite.md).
