from collections import Counter
from datetime import date
from decimal import Decimal
from statistics import median
from typing import Dict, List, Optional, Tuple

from .load import Entry, Finding, clean


def show(value: Decimal) -> str:
    result = format(value, 'f')
    if '.' in result:
        result = result.rstrip('0').rstrip('.')
    return '0' if result in ('-0', '') else result


def _name(entry: Entry) -> str:
    return '%s:%s/%s' % (clean(entry.taxonomy), clean(entry.tag), clean(entry.unit))


def _period(entry: Entry) -> str:
    return '%s %s%s' % (_name(entry), str(entry.start) + '..' if entry.start else '', entry.end)


def _triple(triple: tuple) -> str:
    return '(' + ', '.join('null' if value is None else clean(str(value)) for value in triple) + ')'


def evaluate(entries: List[Entry], as_of: Optional[date]) -> Tuple[List[Finding], int]:
    findings: List[Finding] = []
    contexts: Dict[str, list] = {}
    periods: Dict[tuple, list] = {}
    for entry in entries:
        triple = (entry.fy, entry.fp, entry.form)
        triples = contexts.setdefault(entry.accn, [])
        if triple not in triples:
            triples.append(triple)
        periods.setdefault((entry.taxonomy, entry.tag, entry.unit, entry.start, entry.end), []).append(entry)
    for accn, triples in contexts.items():
        if len(triples) > 1:
            findings.append(Finding('accn-context-mixed', 'error', '%s has %d (fy, fp, form) triples: %s' % (accn, len(triples), ', '.join(_triple(t) for t in triples))))
    nulls = [e for e in entries if e.fy is None]
    if nulls:
        findings.append(Finding('null-context', 'info', '%d entries have no fy; forms: %s' % (len(nulls), ', '.join(sorted(set(clean(e.form) for e in nulls))))))
    offsets = Counter(e.fy - e.end.year for e in entries if e.fy is not None)
    findings.append(Finding('fy-offset', 'info', 'fy minus end year: ' + (', '.join('%d:%d' % (k, offsets[k]) for k in sorted(offsets)) if offsets else 'none')))
    for e in entries:
        if e.filed < e.end:
            findings.append(Finding('filed-before-end', 'warn', '%s[%d]: filed %s is before end %s' % (_name(e), e.index, e.filed, e.end)))
    ordered = [sorted(rows, key=lambda e: (e.filed, e.accn)) for rows in periods.values()]
    repeated = 0
    differs = 0
    lags = []
    for rows in ordered:
        first, latest = rows[0], rows[-1]
        frames = [e for e in rows if e.frame is not None]
        if len(frames) > 1:
            findings.append(Finding('two-frames', 'error', '%s: %d entries carry frame (%s)' % (_period(first), len(frames), ', '.join(e.frame for e in frames))))
        elif frames and (frames[0].filed, frames[0].accn) != (latest.filed, latest.accn):
            frame = frames[0]
            findings.append(Finding('frame-not-latest', 'error', '%s: frame %s is on %s filed %s; latest is %s filed %s' % (_period(first), frame.frame, frame.accn, frame.filed, latest.accn, latest.filed)))
        repeated += len(set(e.accn for e in rows)) > 1
        differs += first.val != latest.val
        if first.form in ('10-K', '10-Q'):
            lags.append((first.filed - first.end).days)
    findings.append(Finding('vintage', 'info', '%d periods, %d repeated in later filings, %d first value differs from latest' % (len(ordered), repeated, differs)))
    lag = 'days from end to first 10-K or 10-Q: n=%d' % len(lags)
    if lags:
        lag += ' min=%d median=%s max=%d' % (min(lags), format(median(lags), 'g'), max(lags))
    findings.append(Finding('lag', 'info', lag))
    if as_of is not None:
        ended = [rows for rows in ordered if rows[0].end <= as_of]
        visible = [(rows, [e for e in rows if e.filed <= as_of]) for rows in ended]
        visible = [(rows, seen) for rows, seen in visible if seen]
        changed = [(rows, seen[-1]) for rows, seen in visible if seen[-1].val != rows[-1].val]
        findings.append(Finding('asof', 'info', 'as of %s: %d periods ended, %d visible, %d not yet filed, %d visible values differ from latest' % (as_of, len(ended), len(visible), len(ended) - len(visible), len(changed))))
        counts: Dict[tuple, int] = {}
        for rows, current in changed:
            latest = rows[-1]
            key = (current.taxonomy, current.tag)
            counts[key] = counts.get(key, 0) + 1
            if counts[key] <= 5:
                findings.append(Finding('lookahead-differs', 'warn', '%s: as-of %s (filed %s) vs latest %s (filed %s)' % (_period(current), show(current.val), current.filed, show(latest.val), latest.filed)))
        for (taxonomy, tag), count in counts.items():
            if count > 5:
                findings.append(Finding('lookahead-differs', 'info', '%s:%s: %d more not listed' % (clean(taxonomy), clean(tag), count - 5)))
    return findings, len(ordered)
