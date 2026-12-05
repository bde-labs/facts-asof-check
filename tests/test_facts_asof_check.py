"""Tests for facts_asof_check. They read the committed samples and write no files."""

import copy
import io
import json
import os
import unittest
from datetime import date
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Tuple

from facts_asof_check.cli import USAGE, main, run
from facts_asof_check.load import InputError, check_entry, parse_date
from facts_asof_check.rules import show

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(os.path.dirname(HERE), "samples")

Q1_A = {"start": "2023-01-01", "end": "2023-03-31", "val": 100, "accn": "0000999999-23-000010",
        "fy": 2023, "fp": "Q1", "form": "10-Q", "filed": "2023-05-05"}
Q1_B = {"start": "2023-01-01", "end": "2023-03-31", "val": 100, "accn": "0000999999-24-000010",
        "fy": 2024, "fp": "Q1", "form": "10-Q", "filed": "2024-05-06", "frame": "CY2023Q1"}
FY_A = {"start": "2023-01-01", "end": "2023-12-31", "val": 400, "accn": "0000999999-24-000003",
        "fy": 2023, "fp": "FY", "form": "10-K", "filed": "2024-02-20"}
FY_B = {"start": "2023-01-01", "end": "2023-12-31", "val": 410, "accn": "0000999999-25-000003",
        "fy": 2024, "fp": "FY", "form": "10-K", "filed": "2025-02-18", "frame": "CY2023"}
AS_A = {"end": "2023-12-31", "val": 1000, "accn": "0000999999-24-000003",
        "fy": 2023, "fp": "FY", "form": "10-K", "filed": "2024-02-20"}
AS_B = {"end": "2023-12-31", "val": 1000, "accn": "0000999999-25-000003",
        "fy": 2024, "fp": "FY", "form": "10-K", "filed": "2025-02-18", "frame": "CY2023Q4I"}

BASE: Dict[str, Any] = {
    "cik": 9999991,
    "entityName": "Example Co",
    "facts": {"us-gaap": {
        "Revenues": {"label": "Revenues", "description": "Made-up revenue rows.",
                     "units": {"USD": [Q1_A, Q1_B, FY_A, FY_B]}},
        "Assets": {"label": "Assets", "description": "Made-up balance rows.",
                   "units": {"USD": [AS_A, AS_B]}},
    }},
}

OFFSET = "fy-offset info: fy minus end year: 0:3, 1:3"
VINTAGE = "vintage info: 3 periods, 3 repeated in later filings, 1 first value differs from latest"
LAG = "lag info: days from end to first 10-K or 10-Q: n=3 min=35 median=51 max=51"
CLEAN = "summary: 6 entries, 0 bad, 3 periods, 0 errors, 0 warnings"
ONE_ERROR = "summary: 6 entries, 0 bad, 3 periods, 1 errors, 0 warnings"
ONE_BAD = "summary: 6 entries, 1 bad, 3 periods, 1 errors, 0 warnings"
LOOKAHEAD = ("lookahead-differs warn: us-gaap:Revenues/USD 2023-01-01..2023-12-31: "
             "as-of 400 (filed 2024-02-20) vs latest 410 (filed 2025-02-18)")


def fixture() -> Dict[str, Any]:
    return copy.deepcopy(BASE)


def revenue(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = doc["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    return rows


def encode(doc: object) -> bytes:
    return json.dumps(doc).encode("utf-8")


def mutated(change: Callable[[Dict[str, Any]], None], as_of: Optional[date] = None) -> Tuple[List[str], int]:
    doc = fixture()
    change(doc)
    return run(encode(doc), as_of)


def entry(**fields: Any) -> Dict[str, Any]:
    row = dict(Q1_A)
    row.update(fields)
    return row


def instant(**fields: Any) -> Dict[str, Any]:
    row = entry(**fields)
    del row["start"]
    return row


def cli(argv: List[str]) -> Tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = main(argv, out, err)
    return code, out.getvalue(), err.getvalue()


def sample(name: str) -> str:
    return os.path.join(SAMPLES, name)


def read_text(name: str) -> str:
    with open(sample(name), encoding="utf-8") as handle:
        return handle.read()


class LoadErrorTests(unittest.TestCase):
    """Every input that cannot be checked raises InputError (exit 2)."""

    def assert_input_error(self, data: bytes, message: str) -> None:
        with self.assertRaises(InputError) as caught:
            run(data)
        self.assertEqual(str(caught.exception), message)

    def test_not_utf8(self) -> None:
        self.assert_input_error(b'{"facts": {"\xff": {}}}', "file is not UTF-8")

    def test_invalid_json(self) -> None:
        self.assert_input_error(b'{"facts": }', "invalid JSON (line 1 column 11)")

    def test_top_level_not_object(self) -> None:
        self.assert_input_error(b"[]", "top level is not an object")

    def test_no_facts(self) -> None:
        self.assert_input_error(b'{"cik": 1, "entityName": "Example Co"}', "no facts")

    def test_facts_not_object(self) -> None:
        self.assert_input_error(b'{"facts": []}', "facts is not an object")

    def test_taxonomy_not_object(self) -> None:
        self.assert_input_error(b'{"facts": {"us-gaap": []}}', "facts.us-gaap is not an object")

    def test_tag_not_object(self) -> None:
        self.assert_input_error(b'{"facts": {"us-gaap": {"Assets": 1}}}', "us-gaap:Assets is not an object")

    def test_unknown_top_key(self) -> None:
        self.assert_input_error(b'{"facts": {}, "extra": 1}', 'top level: unknown key "extra"')

    def test_unknown_tag_key(self) -> None:
        self.assert_input_error(b'{"facts": {"us-gaap": {"Assets": {"units": {}, "notes": ""}}}}',
                                'us-gaap:Assets: unknown key "notes"')

    def test_tag_without_units(self) -> None:
        self.assert_input_error(b'{"facts": {"us-gaap": {"Assets": {"label": "Assets"}}}}',
                                "us-gaap:Assets: no units")

    def test_units_not_object(self) -> None:
        self.assert_input_error(b'{"facts": {"us-gaap": {"Assets": {"units": []}}}}',
                                "us-gaap:Assets units is not an object")

    def test_unit_rows_not_list(self) -> None:
        self.assert_input_error(b'{"facts": {"us-gaap": {"Assets": {"units": {"USD": {}}}}}}',
                                "us-gaap:Assets/USD is not a list")

    def test_duplicate_key(self) -> None:
        self.assert_input_error(b'{"facts": {}, "facts": {}}', 'duplicate key "facts"')

    def test_nan_rejected(self) -> None:
        self.assert_input_error(b'{"facts": {"us-gaap": {"A": {"units": {"USD": [{"val": NaN}]}}}}}',
                                "NaN or Infinity is not allowed")

    def test_integer_too_long(self) -> None:
        self.assert_input_error(b'{"facts": {}, "cik": ' + b"9" * 5000 + b"}",
                                "an integer has more than 30 digits")

    def test_integer_of_30_digits_allowed(self) -> None:
        lines, code = run(b'{"facts": {}, "cik": ' + b"9" * 30 + b"}")
        self.assertEqual(code, 0)

    def test_float_exponent_too_large(self) -> None:
        message = "a float has more than 40 characters or an exponent outside -30..30"
        for token in (b"1e999999999", b"1e-999999999", b"1e9999999999999999999", b"1e31", b"0e-31"):
            self.assert_input_error(b'{"facts": {}, "cik": ' + token + b"}", message)

    def test_float_too_long(self) -> None:
        self.assert_input_error(b'{"facts": {}, "cik": 1.' + b"0" * 39 + b"}",
                                "a float has more than 40 characters or an exponent outside -30..30")

    def test_float_in_range_allowed(self) -> None:
        for token in (b"1e30", b"1e-30", b"-2.5E+3", b"1." + b"0" * 38):
            self.assertEqual(run(b'{"facts": {}, "cik": ' + token + b"}")[1], 0)

    def test_nested_too_deeply(self) -> None:
        self.assert_input_error(b"[" * 100000, "JSON is nested too deeply")
        self.assert_input_error(b"[" * 65 + b"]" * 65, "JSON is nested too deeply")
        self.assert_input_error(b"[" * 64 + b"]" * 64, "top level is not an object")
        quoted = json.dumps({
            "entityName": r'\"' + "[" * 200 + r'\\' + "{" * 200,
            "facts": {},
        }).encode("utf-8")
        self.assertEqual(run(quoted)[1], 0)


class FixtureTests(unittest.TestCase):
    """The clean made-up file and its four as-of dates."""

    def test_valid_no_flag(self) -> None:
        self.assertEqual(run(encode(fixture())), ([OFFSET, VINTAGE, LAG, CLEAN], 0))

    def test_asof_2023_06_30(self) -> None:
        lines, code = run(encode(fixture()), date(2023, 6, 30))
        self.assertEqual(code, 0)
        self.assertEqual(lines[3], "asof info: as of 2023-06-30: 1 periods ended, 1 visible, "
                                   "0 not yet filed, 0 visible values differ from latest")
        self.assertEqual(lines[4:], [CLEAN])

    def test_asof_2023_12_31(self) -> None:
        lines, code = run(encode(fixture()), date(2023, 12, 31))
        self.assertEqual(code, 0)
        self.assertEqual(lines[3], "asof info: as of 2023-12-31: 3 periods ended, 1 visible, "
                                   "2 not yet filed, 0 visible values differ from latest")
        self.assertEqual(lines[4:], [CLEAN])

    def test_asof_2024_03_01(self) -> None:
        lines, code = run(encode(fixture()), date(2024, 3, 1))
        self.assertEqual(code, 0)
        self.assertEqual(lines, [
            OFFSET, VINTAGE, LAG,
            "asof info: as of 2024-03-01: 3 periods ended, 3 visible, 0 not yet filed, "
            "1 visible values differ from latest",
            LOOKAHEAD,
            "summary: 6 entries, 0 bad, 3 periods, 0 errors, 1 warnings",
        ])

    def test_asof_2025_03_01(self) -> None:
        lines, code = run(encode(fixture()), date(2025, 3, 1))
        self.assertEqual(code, 0)
        self.assertEqual(lines[3], "asof info: as of 2025-03-01: 3 periods ended, 3 visible, "
                                   "0 not yet filed, 0 visible values differ from latest")
        self.assertEqual(lines[4:], [CLEAN])

    def test_asof_on_filed_date_is_visible(self) -> None:
        lines, code = run(encode(fixture()), date(2024, 2, 20))
        self.assertEqual(lines[3], "asof info: as of 2024-02-20: 3 periods ended, 3 visible, "
                                   "0 not yet filed, 1 visible values differ from latest")

    def test_empty_facts(self) -> None:
        self.assertEqual(run(b'{"facts": {}}'), ([
            "fy-offset info: fy minus end year: none",
            "vintage info: 0 periods, 0 repeated in later filings, 0 first value differs from latest",
            "lag info: days from end to first 10-K or 10-Q: n=0",
            "summary: 0 entries, 0 bad, 0 periods, 0 errors, 0 warnings",
        ], 0))


class MutationTests(unittest.TestCase):
    """The closed list of one-change mutations of the clean fixture."""

    def test_frame_not_latest(self) -> None:
        def change(doc: Dict[str, Any]) -> None:
            del revenue(doc)[3]["frame"]
            revenue(doc)[2]["frame"] = "CY2023"
        self.assertEqual(mutated(change), ([
            OFFSET,
            "frame-not-latest error: us-gaap:Revenues/USD 2023-01-01..2023-12-31: frame CY2023 is on "
            "0000999999-24-000003 filed 2024-02-20; latest is 0000999999-25-000003 filed 2025-02-18",
            VINTAGE, LAG, ONE_ERROR], 1))

    def test_two_frames(self) -> None:
        def change(doc: Dict[str, Any]) -> None:
            revenue(doc)[2]["frame"] = "CY2023"
        self.assertEqual(mutated(change), ([
            OFFSET,
            "two-frames error: us-gaap:Revenues/USD 2023-01-01..2023-12-31: 2 entries carry frame (CY2023, CY2023)",
            VINTAGE, LAG, ONE_ERROR], 1))

    def test_accn_context_mixed(self) -> None:
        def change(doc: Dict[str, Any]) -> None:
            revenue(doc)[0]["accn"] = "0000999999-24-000010"
        lines, code = mutated(change)
        self.assertEqual(code, 1)
        self.assertEqual(lines[0], "accn-context-mixed error: 0000999999-24-000010 has 2 (fy, fp, form) "
                                   "triples: (2023, Q1, 10-Q), (2024, Q1, 10-Q)")
        self.assertEqual(lines[1], OFFSET)
        self.assertEqual(lines[2], "vintage info: 3 periods, 2 repeated in later filings, "
                                   "1 first value differs from latest")
        self.assertEqual(lines[-1], ONE_ERROR)

    def test_bad_accn(self) -> None:
        def change(doc: Dict[str, Any]) -> None:
            revenue(doc)[0]["accn"] = "999999-23-10"
        lines, code = mutated(change)
        self.assertEqual(code, 1)
        self.assertEqual(lines[0], 'bad-accn error: us-gaap:Revenues/USD[1]: accn "999999-23-10" '
                                   "is not NNNNNNNNNN-YY-NNNNNN")
        self.assertEqual(lines[-1], ONE_BAD)

    def test_filed_before_end(self) -> None:
        def change(doc: Dict[str, Any]) -> None:
            revenue(doc)[0]["filed"] = "2023-03-01"
        lines, code = mutated(change)
        self.assertEqual(code, 0)
        self.assertEqual(lines[1], "filed-before-end warn: us-gaap:Revenues/USD[1]: "
                                   "filed 2023-03-01 is before end 2023-03-31")
        self.assertEqual(lines[3], "lag info: days from end to first 10-K or 10-Q: n=3 min=-30 median=51 max=51")
        self.assertEqual(lines[-1], "summary: 6 entries, 0 bad, 3 periods, 0 errors, 1 warnings")

    def test_null_context(self) -> None:
        def change(doc: Dict[str, Any]) -> None:
            revenue(doc)[0].update({"fy": None, "fp": None, "form": "8-K"})
        lines, code = mutated(change)
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "null-context info: 1 entries have no fy; forms: 8-K")
        self.assertEqual(lines[1], "fy-offset info: fy minus end year: 0:2, 1:3")
        self.assertEqual(lines[3], "lag info: days from end to first 10-K or 10-Q: n=2 min=51 median=51 max=51")
        self.assertEqual(lines[-1], CLEAN)

    def test_start_after_end(self) -> None:
        def change(doc: Dict[str, Any]) -> None:
            revenue(doc)[0]["start"] = "2023-04-01"
        lines, code = mutated(change)
        self.assertEqual(code, 1)
        self.assertEqual(lines[0], "bad-shape error: us-gaap:Revenues/USD[1]: start 2023-04-01 is after end 2023-03-31")
        self.assertEqual(lines[-1], ONE_BAD)

    def test_val_string(self) -> None:
        def change(doc: Dict[str, Any]) -> None:
            revenue(doc)[0]["val"] = "100"
        lines, code = mutated(change)
        self.assertEqual(code, 1)
        self.assertEqual(lines[0], "bad-shape error: us-gaap:Revenues/USD[1]: val is not a JSON number")
        self.assertEqual(lines[-1], ONE_BAD)

    def test_missing_filed(self) -> None:
        def change(doc: Dict[str, Any]) -> None:
            del revenue(doc)[0]["filed"]
        lines, code = mutated(change)
        self.assertEqual(code, 1)
        self.assertEqual(lines[0], 'bad-shape error: us-gaap:Revenues/USD[1]: missing key "filed"')
        self.assertEqual(lines[-1], ONE_BAD)


class ShapeTests(unittest.TestCase):
    """check_entry: the first shape problem of one entry, in the fixed order."""

    def assert_shape(self, raw: object, check: Optional[str], message: str) -> None:
        self.assertEqual(check_entry(raw), (check, message))

    def test_good_entry(self) -> None:
        self.assert_shape(entry(), None, "")
        self.assert_shape(entry(start=None), "bad-shape", "start null is not a YYYY-MM-DD date")
        self.assert_shape({k: v for k, v in Q1_A.items() if k not in ("start", "fy", "fp")}, None, "")

    def test_entry_not_object(self) -> None:
        self.assert_shape([1], "bad-shape", "entry is not an object")

    def test_unknown_entry_key(self) -> None:
        self.assert_shape(entry(segment="x"), "bad-shape", 'unknown key "segment"')

    def test_missing_keys_in_order(self) -> None:
        row: Dict[str, Any] = {}
        for key in ("accn", "end", "filed", "val", "form"):
            self.assert_shape(row, "bad-shape", "missing key %s" % json.dumps(key))
            row[key] = Q1_A[key]
        self.assert_shape(row, None, "")

    def test_accn_forms(self) -> None:
        self.assert_shape(entry(accn=1), "bad-accn", "accn 1 is not NNNNNNNNNN-YY-NNNNNN")
        self.assert_shape(entry(accn="0000999999-23-00001"), "bad-accn",
                          'accn "0000999999-23-00001" is not NNNNNNNNNN-YY-NNNNNN')
        self.assert_shape(entry(accn="0000999999-23-000010\n"), "bad-accn",
                          'accn "0000999999-23-000010\\n" is not NNNNNNNNNN-YY-NNNNNN')
        self.assert_shape(entry(accn="\u0660000999999-23-000010"), "bad-accn",
                          'accn "\\u0660000999999-23-000010" is not NNNNNNNNNN-YY-NNNNNN')

    def test_bad_dates(self) -> None:
        self.assert_shape(entry(end="2023-02-30"), "bad-shape", 'end "2023-02-30" is not a YYYY-MM-DD date')
        self.assert_shape(entry(filed="2023-5-05"), "bad-shape", 'filed "2023-5-05" is not a YYYY-MM-DD date')
        self.assert_shape(entry(start=20230101), "bad-shape", "start 20230101 is not a YYYY-MM-DD date")

    def test_val_types(self) -> None:
        self.assert_shape(entry(val=True), "bad-shape", "val is not a JSON number")
        self.assert_shape(entry(val=None), "bad-shape", "val is not a JSON number")
        self.assert_shape(entry(val=Decimal("1.5")), None, "")

    def test_form_empty(self) -> None:
        self.assert_shape(entry(form=""), "bad-shape", "form is not a non-empty string")
        self.assert_shape(entry(form=None), "bad-shape", "form is not a non-empty string")

    def test_fy_not_int(self) -> None:
        self.assert_shape(entry(fy="2023"), "bad-shape", "fy is not an integer or null")
        self.assert_shape(entry(fy=True), "bad-shape", "fy is not an integer or null")
        self.assert_shape(entry(fy=Decimal("2023.0")), "bad-shape", "fy is not an integer or null")

    def test_fp_not_string(self) -> None:
        self.assert_shape(entry(fp=1), "bad-shape", "fp is not a string or null")

    def test_bad_frame(self) -> None:
        for good in ("CY2023", "CY2023Q1", "CY2023Q4I"):
            self.assert_shape(entry(frame=good), None, "")
        for bad in ("CY2023Q5", "CY2023I", "CY2023Q1 ", "cy2023"):
            self.assert_shape(entry(frame=bad), "bad-shape",
                              "frame %s is not CYnnnn, CYnnnnQn or CYnnnnQnI" % json.dumps(bad))
        self.assert_shape(entry(frame=None), "bad-shape",
                          "frame null is not CYnnnn, CYnnnnQn or CYnnnnQnI")

    def test_parse_date(self) -> None:
        self.assertEqual(parse_date("2024-02-29"), date(2024, 2, 29))
        self.assertIsNone(parse_date("2023-02-29"))
        self.assertIsNone(parse_date(" 2023-01-01"))
        self.assertIsNone(parse_date("2023-01-01T00:00"))


class RuleTests(unittest.TestCase):
    """Rules beyond the one-change mutations."""

    def test_lookahead_limit(self) -> None:
        rows = []
        for month in range(1, 8):
            end = "2023-%02d-28" % month
            rows.append(instant(end=end, val=month, accn="0000999999-23-0000%02d" % month,
                              filed="2023-%02d-28" % (month + 1)))
            rows.append(instant(end=end, val=month + 100, accn="0000999999-24-0000%02d" % month,
                              fy=2024, filed="2024-06-01"))
        doc = {"facts": {"dei": {"Shares": {"units": {"shares": rows}}}}}
        lines, code = run(encode(doc), date(2023, 12, 31))
        self.assertEqual(code, 0)
        self.assertEqual(lines[2], "lag info: days from end to first 10-K or 10-Q: n=7 min=28 median=31 max=31")
        self.assertEqual(lines[3], "asof info: as of 2023-12-31: 7 periods ended, 7 visible, "
                                   "0 not yet filed, 7 visible values differ from latest")
        self.assertEqual(lines[4], "lookahead-differs warn: dei:Shares/shares 2023-01-28: "
                                   "as-of 1 (filed 2023-02-28) vs latest 101 (filed 2024-06-01)")
        self.assertEqual(len([line for line in lines if line.startswith("lookahead-differs warn")]), 5)
        self.assertEqual(lines[9], "lookahead-differs info: dei:Shares: 2 more not listed")
        self.assertEqual(lines[10], "summary: 14 entries, 0 bad, 7 periods, 0 errors, 5 warnings")

    def test_lag_median_even_and_forms(self) -> None:
        rows = [
            entry(end="2023-03-31", filed="2023-05-01"),
            entry(start="2023-04-01", end="2023-06-30", filed="2023-08-01"),
            entry(start="2023-07-01", end="2023-09-30", form="8-K", accn="0000999999-23-000099", filed="2023-10-01"),
            entry(start="2023-07-01", end="2023-09-30", filed="2023-11-01"),
        ]
        doc = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}
        lines, code = run(encode(doc))
        self.assertEqual(lines[0], "fy-offset info: fy minus end year: 0:4")
        self.assertEqual(lines[2], "lag info: days from end to first 10-K or 10-Q: n=2 min=31 median=31.5 max=32")

    def test_same_filed_date_orders_by_accn(self) -> None:
        rows = [
            entry(val=7, accn="0000999999-23-000020", filed="2023-05-05"),
            entry(val=5, accn="0000999999-23-000011", filed="2023-05-05", frame="CY2023Q1"),
        ]
        doc = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}
        lines, code = run(encode(doc), date(2023, 5, 5))
        self.assertEqual(code, 1)
        self.assertEqual(lines[1], "frame-not-latest error: us-gaap:Revenues/USD 2023-01-01..2023-03-31: "
                                   "frame CY2023Q1 is on 0000999999-23-000011 filed 2023-05-05; "
                                   "latest is 0000999999-23-000020 filed 2023-05-05")
        self.assertEqual(lines[2], "vintage info: 1 periods, 1 repeated in later filings, "
                                   "1 first value differs from latest")
        self.assertEqual(lines[4], "asof info: as of 2023-05-05: 1 periods ended, 1 visible, "
                                   "0 not yet filed, 0 visible values differ from latest")

    def test_null_context_forms_sorted(self) -> None:
        rows = [entry(fy=None, fp=None, form="S-8"), entry(fy=None, fp=None, form="8-K"),
                entry(fy=None, fp=None, form="DEF 14A"), entry(fy=None, fp=None, form="8-K")]
        doc = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}
        lines, code = run(encode(doc))
        self.assertEqual(lines[1], "null-context info: 4 entries have no fy; forms: 8-K, DEF 14A, S-8")

    def test_names_escaped(self) -> None:
        row = entry(fy=None, fp="Q\u00e9", form="8-K\nsummary: fake")
        doc = {"facts": {"x\u00e9": {"\ud800": {"units": {"a\nb": [row]}}}}}
        lines, code = run(encode(doc), date(2023, 12, 31))
        self.assertEqual(code, 0)
        self.assertEqual(lines, [
            "null-context info: 1 entries have no fy; forms: 8-K\\nsummary: fake",
            "fy-offset info: fy minus end year: none",
            "vintage info: 1 periods, 0 repeated in later filings, 0 first value differs from latest",
            "lag info: days from end to first 10-K or 10-Q: n=0",
            "asof info: as of 2023-12-31: 1 periods ended, 1 visible, 0 not yet filed, "
            "0 visible values differ from latest",
            "summary: 1 entries, 0 bad, 1 periods, 0 errors, 0 warnings",
        ])
        doc["facts"]["x\u00e9"]["\ud800"]["units"]["a\nb"] = {}
        with self.assertRaises(InputError) as caught:
            run(encode(doc))
        self.assertEqual(str(caught.exception), "x\\u00e9:\\ud800/a\\nb is not a list")
        doc["facts"]["x\u00e9"]["\ud800"]["units"]["a\nb"] = [dict(row, fy=2023, form="\u00e9", accn="0000999999-23-000099")]
        lines, code = run(encode(doc))
        self.assertEqual(lines[0], "fy-offset info: fy minus end year: 0:1")
        doc["facts"]["x\u00e9"]["\ud800"]["units"]["a\nb"] = [row, dict(row, fy=2023, filed="2023-03-01")]
        lines, code = run(encode(doc))
        self.assertEqual(lines[0], "accn-context-mixed error: 0000999999-23-000010 has 2 (fy, fp, form) triples: "
                                   "(null, Q\\u00e9, 8-K\\nsummary: fake), (2023, Q\\u00e9, 8-K\\nsummary: fake)")
        self.assertEqual(lines[3], "filed-before-end warn: x\\u00e9:\\ud800/a\\nb[2]: filed 2023-03-01 is before end 2023-03-31")
        for line in lines:
            self.assertTrue(line.isascii() and "\n" not in line)

    def test_decimal_values_exact(self) -> None:
        data = (b'{"facts": {"us-gaap": {"EarningsPerShareBasic": {"units": {"USD/shares": ['
                b'{"end": "2023-03-31", "start": "2023-01-01", "val": 1.50, "accn": "0000999999-23-000010", '
                b'"form": "10-Q", "filed": "2023-05-05"}, '
                b'{"end": "2023-03-31", "start": "2023-01-01", "val": 1.5, "accn": "0000999999-24-000010", '
                b'"form": "10-Q", "filed": "2024-05-06"}, '
                b'{"end": "2023-06-30", "start": "2023-04-01", "val": 0.1, "accn": "0000999999-23-000020", '
                b'"form": "10-Q", "filed": "2023-08-05"}, '
                b'{"end": "2023-06-30", "start": "2023-04-01", "val": 1E-1, "accn": "0000999999-24-000020", '
                b'"form": "10-Q", "filed": "2024-08-05"}]}}}}}')
        lines, code = run(data, date(2023, 12, 31))
        self.assertEqual(lines[0], "null-context info: 4 entries have no fy; forms: 10-Q")
        self.assertEqual(lines[1], "fy-offset info: fy minus end year: none")
        self.assertEqual(lines[2], "vintage info: 2 periods, 2 repeated in later filings, "
                                   "0 first value differs from latest")

    def test_show(self) -> None:
        self.assertEqual(show(Decimal("400")), "400")
        self.assertEqual(show(Decimal("1.50")), "1.5")
        self.assertEqual(show(Decimal("1E+3")), "1000")
        self.assertEqual(show(Decimal("-0.0")), "0")
        self.assertEqual(show(Decimal("-2.25")), "-2.25")

class CliTests(unittest.TestCase):
    """main(): arguments, files and exit codes 0, 1 and 2."""

    def test_cli_valid_sample(self) -> None:
        code, out, err = cli([sample("valid.json")])
        self.assertEqual((code, out, err), (0, read_text("valid.expected"), ""))

    def test_cli_valid_sample_as_of(self) -> None:
        code, out, err = cli(["--as-of", "2024-03-01", sample("valid.json")])
        self.assertEqual((code, out, err), (0, read_text("valid-asof.expected"), ""))

    def test_cli_fail_sample(self) -> None:
        code, out, err = cli([sample("fail.json")])
        self.assertEqual((code, out, err), (1, read_text("fail.expected"), ""))

    def test_cli_bad_samples(self) -> None:
        cases = [
            ("not-json.json", "invalid JSON (line 1 column 11)"),
            ("no-facts.json", "no facts"),
            ("duplicate-key.json", 'duplicate key "val"'),
        ]
        for name, message in cases:
            path = sample(os.path.join("bad", name))
            self.assertEqual(cli([path]), (2, "", "facts-asof-check: %s: %s\n" % (path, message)))

    def test_cli_missing_file(self) -> None:
        path = sample("no-such-file.json")
        self.assertEqual(cli([path]), (2, "", "facts-asof-check: cannot read %s\n" % path))

    def test_cli_usage_errors(self) -> None:
        valid = sample("valid.json")
        cases = [
            ([], "no FILE.json given"),
            ([valid, valid], "unexpected argument %s" % valid),
            (["-x", valid], "unexpected argument -x"),
            ([valid, "--as-of"], "--as-of needs one YYYY-MM-DD date"),
            ([valid, "--as-of", "2024-13-01"], "--as-of 2024-13-01 is not a YYYY-MM-DD date"),
            ([valid, "--as-of", "2024-01-01", "--as-of", "2024-01-02"], "--as-of needs one YYYY-MM-DD date"),
            (["--as-of=2024-01-01", valid], "unexpected argument --as-of=2024-01-01"),
        ]
        for argv, message in cases:
            self.assertEqual(cli(argv), (2, "", "facts-asof-check: %s\n%s\n" % (message, USAGE)))


if __name__ == "__main__":
    unittest.main()
