import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import List, NamedTuple, Optional, Tuple


class InputError(Exception):
    pass


MAX_JSON_DEPTH = 64
_JSON_STRUCT_RE = re.compile(r'["\[\]{}]')


def _exceeds_json_depth(text: str, limit: int = MAX_JSON_DEPTH) -> bool:
    depth = 0
    pos = 0
    n = len(text)
    while pos < n:
        match = _JSON_STRUCT_RE.search(text, pos)
        if match is None:
            return False
        ch = match.group()
        pos = match.end()
        if ch == '"':
            while pos < n:
                end = text.find('"', pos)
                if end == -1:
                    return False
                bs = end - 1
                while bs >= pos and text[bs] == '\\':
                    bs -= 1
                pos = end + 1
                if (end - 1 - bs) % 2 == 0:
                    break
        elif ch in '[{':
            depth += 1
            if depth > limit:
                return True
        elif depth > 0:
            depth -= 1
    return False


class Finding(NamedTuple):
    check: str
    severity: str
    message: str


class Entry(NamedTuple):
    taxonomy: str
    tag: str
    unit: str
    index: int
    start: Optional[date]
    end: date
    val: Decimal
    accn: str
    fy: Optional[int]
    fp: Optional[str]
    form: str
    filed: date
    frame: Optional[str]


def clean(text: str) -> str:
    return json.dumps(text)[1:-1]


def parse_date(text: object) -> Optional[date]:
    if not isinstance(text, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def check_entry(raw: object) -> Tuple[Optional[str], str]:
    if not isinstance(raw, dict):
        return 'bad-shape', 'entry is not an object'
    for key in raw:
        if key not in ('start', 'end', 'val', 'accn', 'fy', 'fp', 'form', 'filed', 'frame'):
            return 'bad-shape', 'unknown key ' + json.dumps(key)
    for key in ('accn', 'end', 'filed', 'val', 'form'):
        if key not in raw:
            return 'bad-shape', 'missing key ' + json.dumps(key)
    accn = raw['accn']
    if not isinstance(accn, str) or not re.fullmatch(r'[0-9]{10}-[0-9]{2}-[0-9]{6}', accn):
        return 'bad-accn', 'accn %s is not NNNNNNNNNN-YY-NNNNNN' % json.dumps(accn, default=str)
    for key in ('end', 'filed', 'start'):
        if key in raw and parse_date(raw[key]) is None:
            return 'bad-shape', '%s %s is not a YYYY-MM-DD date' % (key, json.dumps(raw[key], default=str))
    if 'start' in raw and parse_date(raw['start']) > parse_date(raw['end']):
        return 'bad-shape', 'start %s is after end %s' % (raw['start'], raw['end'])
    if isinstance(raw['val'], bool) or not isinstance(raw['val'], (int, Decimal)):
        return 'bad-shape', 'val is not a JSON number'
    if not isinstance(raw['form'], str) or not raw['form']:
        return 'bad-shape', 'form is not a non-empty string'
    fy = raw.get('fy')
    if fy is not None and (isinstance(fy, bool) or not isinstance(fy, int)):
        return 'bad-shape', 'fy is not an integer or null'
    if raw.get('fp') is not None and not isinstance(raw['fp'], str):
        return 'bad-shape', 'fp is not a string or null'
    if 'frame' in raw and (not isinstance(raw['frame'], str) or not re.fullmatch(r'CY[0-9]{4}(?:Q[1-4]I?)?', raw['frame'])):
        return 'bad-shape', 'frame %s is not CYnnnn, CYnnnnQn or CYnnnnQnI' % json.dumps(raw['frame'], default=str)
    return None, ''


def _integer(token: str) -> int:
    if len(token.lstrip('-')) > 30:
        raise InputError('an integer has more than 30 digits')
    return int(token)


def _float(token: str) -> Decimal:
    try:
        value = Decimal(token)
        if len(token) > 40 or abs(value.adjusted()) > 30:
            raise InvalidOperation
        return value
    except InvalidOperation:
        raise InputError('a float has more than 40 characters or an exponent outside -30..30')


def _constant(token: str) -> None:
    raise InputError('NaN or Infinity is not allowed')


def _pairs(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError('duplicate key ' + json.dumps(key))
        result[key] = value
    return result


def load(data: bytes) -> Tuple[List[Entry], List[Finding], int]:
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        raise InputError('file is not UTF-8')
    if _exceeds_json_depth(text):
        raise InputError('JSON is nested too deeply')
    try:
        doc = json.loads(text, parse_int=_integer, parse_float=_float, parse_constant=_constant, object_pairs_hook=_pairs)
    except json.JSONDecodeError as exc:
        raise InputError('invalid JSON (line %d column %d)' % (exc.lineno, exc.colno))
    except RecursionError:
        raise InputError('JSON is nested too deeply')
    if not isinstance(doc, dict):
        raise InputError('top level is not an object')
    for key in doc:
        if key not in ('cik', 'entityName', 'facts'):
            raise InputError('top level: unknown key ' + json.dumps(key))
    if 'facts' not in doc:
        raise InputError('no facts')
    if not isinstance(doc['facts'], dict):
        raise InputError('facts is not an object')
    entries: List[Entry] = []
    findings: List[Finding] = []
    total = 0
    for taxonomy, tags in doc['facts'].items():
        if not isinstance(tags, dict):
            raise InputError('facts.%s is not an object' % clean(taxonomy))
        for tag, item in tags.items():
            name = clean(taxonomy) + ':' + clean(tag)
            if not isinstance(item, dict):
                raise InputError(name + ' is not an object')
            for key in item:
                if key not in ('label', 'description', 'units'):
                    raise InputError(name + ': unknown key ' + json.dumps(key))
            if 'units' not in item:
                raise InputError(name + ': no units')
            if not isinstance(item['units'], dict):
                raise InputError(name + ' units is not an object')
            for unit, rows in item['units'].items():
                label = name + '/' + clean(unit)
                if not isinstance(rows, list):
                    raise InputError(label + ' is not a list')
                for index, raw in enumerate(rows, 1):
                    total += 1
                    check, message = check_entry(raw)
                    if check:
                        findings.append(Finding(check, 'error', '%s[%d]: %s' % (label, index, message)))
                    else:
                        entries.append(Entry(taxonomy, tag, unit, index, parse_date(raw.get('start')), parse_date(raw['end']), Decimal(raw['val']), raw['accn'], raw.get('fy'), raw.get('fp'), raw['form'], parse_date(raw['filed']), raw.get('frame')))
    return entries, findings, total
