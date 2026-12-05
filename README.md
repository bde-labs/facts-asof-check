# facts-asof-check

Check one saved SEC company-facts JSON file for shape, vintage, and as-of visibility.

[![Checks](https://github.com/bde-labs/facts-asof-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/facts-asof-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/facts-asof-check facts-asof-check path/to/companyfacts.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/facts-asof-check
facts-asof-check path/to/companyfacts.json

# Or clone the repository and run on a bundled sample
git clone https://github.com/bde-labs/facts-asof-check.git && cd facts-asof-check
python3 -B -m facts_asof_check samples/valid.json
```

The bundled invented sample exits 0:

```
fy-offset info: fy minus end year: 0:3, 1:3
vintage info: 3 periods, 3 repeated in later filings, 1 first value differs from latest
lag info: days from end to first 10-K or 10-Q: n=3 min=35 median=51 max=51
summary: 6 entries, 0 bad, 3 periods, 0 errors, 0 warnings
```

**Engineering demo on made-up data.** This repository holds no real company file, and the tool never connects to the network. It reads one saved SEC "company facts" JSON file (the file that `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json` returns), checks its shape, shows which fields describe the filing and which describe the period, counts values that later filings repeated or changed, and, given a date, rebuilds what a backtest could have known on that date. It gives no valuation, forecast, trading or investment view, and it makes no claim about any company.

## Get a file

Download your own copy. Follow the SEC's fair-access rules and send a descriptive `User-Agent` header. The committed samples are invented (`Example Co`); they are not SEC rows.

## Usage

```
python3 -B -m facts_asof_check FILE.json [--as-of YYYY-MM-DD]
```

`FILE.json` is UTF-8 JSON with the keys `cik`, `entityName` and `facts`. `facts` maps a taxonomy (`us-gaap`, `dei`, `ifrs-full`, ...) to tags. Each tag has `label`, `description` and `units`. `units` maps a unit (`USD`, `shares`, ...) to a list of entries:

```
{"start": "2023-01-01", "end": "2023-12-31", "val": 410, "accn": "0000999999-25-000003",
 "fy": 2024, "fp": "FY", "form": "10-K", "filed": "2025-02-18", "frame": "CY2023"}
```

`start` is present only for duration facts. `frame` is present on at most one entry per period. A *period* is the set of entries with the same taxonomy, tag, unit, `start` (or none) and `end`.

## Output and exit codes

Each finding is one line: `<check-id> <severity>: <message>`. Names and text from the file are printed with JSON string escapes, so every output line is ASCII and a name cannot start a new line. Severities are `error`, `warn` and `info`. Entries are named `<taxonomy>:<tag>/<unit>[<n>]`, where `n` counts from 1 in the unit's list. Periods are named `<taxonomy>:<tag>/<unit> <start>..<end>`, or `<taxonomy>:<tag>/<unit> <end>` for an instant. The last line is `summary: <entries> entries, <bad> bad, <periods> periods, <errors> errors, <warnings> warnings`.

- Exit 0: no `error`.
- Exit 1: at least one `error`.
- Exit 2: the tool cannot check the file or the arguments. Bad arguments write the reason and the usage line to stderr. Every other cause writes one line to stderr: a file that cannot be read, bytes that are not UTF-8, invalid JSON, a duplicate key, `NaN` or `Infinity`, an integer with more than 30 digits, a float with more than 40 characters or an exponent outside -30..30, JSON nested too deeply, a top level that is not an object, no `facts`, an unknown key at the top level or in a tag, and a `facts`, taxonomy, tag, `units` or unit list of the wrong JSON type.

## The checks

- `shape`: each entry has `accn`, `end`, `filed`, `val` and `form`, and no keys other than `start`, `end`, `val`, `accn`, `fy`, `fp`, `form`, `filed` and `frame`. Dates are `YYYY-MM-DD`. `start` is not after `end`. `val` is a JSON number (not a string or a boolean). `form` is a non-empty string. `fy` is an integer or null. `fp` is a string or null. `frame` matches `CYnnnn`, `CYnnnnQn` or `CYnnnnQnI`. `accn` matches `NNNNNNNNNN-YY-NNNNNN`. A failure is `bad-accn` or `bad-shape` (error), and only the first problem of each entry is reported. A bad entry takes no part in the other checks.
- `context`:
  - `accn-context-mixed` (error): one accession number with more than one `(fy, fp, form)` triple.
  - `null-context` (info): how many entries have no `fy`, and their forms.
  - `fy-offset` (info): a histogram of `fy` minus the year of `end`.
  - `filed-before-end` (warn): an entry filed before its `end` date. The tool does not guess why.
- `vintage`: entries in a period are ordered by `filed`, then `accn`. The last one is the latest.
  - `two-frames` (error): more than one entry in a period carries `frame`.
  - `frame-not-latest` (error): the `frame` entry is not the latest filed entry.
  - `vintage` (info): periods, periods repeated in later filings (more than one accession), and periods whose first-filed value differs from the latest value. Two entries with the same accession count as one filing, so a period can differ without being repeated.
  - `lag` (info): days from `end` to the first filing, over periods whose first filing is a `10-K` or `10-Q`: count, min, median and max.
- `as-of` (only with `--as-of`): a period has *ended* when `end` is on or before the date. It is *visible* when some entry was filed on or before the date. Its as-of value is the latest visible entry.
  - `asof` (info): periods ended, visible, not yet filed, and visible periods whose as-of value differs from the latest value.
  - `lookahead-differs` (warn): one line for each such period, showing both values. At most 5 lines are listed for each tag, and one `lookahead-differs` `info` line gives the number not listed. The `asof` line always has the full count.

## `fy` and `fp` are filing labels

`fy` and `fp` describe the filing that reported a value, not the period of the value. A `Q1` entry can be a balance at the end of the prior year, and a later 10-K repeats earlier years under its own `fy`. Do not use `fy` and `fp` as period labels. Use `start` and `end`.

## Limits

- The as-of view uses the `filed` field. It is a date, not a time of day. The tool does not model acceptance times or the delay of a data vendor.
- A table built only from entries with `frame` is a latest-vintage table, not a point-in-time table.
- The tool cannot show whether a company's own numbers are right, how a vendor timestamps data, or when a value was available during a day.
- Values are compared exactly as decimals (`1.50` equals `1.5`). The tool does no unit conversion and no tag mapping.

## Check

```
bash check
```

The check runs the unit tests and the CLI on the samples, offline, with the standard library only, and writes no files.

## Contributing

Bug reports and sanitized fixtures are welcome. Open an [issue](https://github.com/bde-labs/facts-asof-check/issues) or start a [discussion](https://github.com/bde-labs/facts-asof-check/discussions). Run `bash check` from the repository root to verify all tests offline.
