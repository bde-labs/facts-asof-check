import sys
from datetime import date
from typing import List, Optional, TextIO, Tuple

from .load import InputError, load, parse_date
from .rules import evaluate

USAGE = 'usage: python3 -B -m facts_asof_check FILE.json [--as-of YYYY-MM-DD]'


def run(data: bytes, as_of: Optional[date] = None) -> Tuple[List[str], int]:
    entries, findings, total = load(data)
    results, periods = evaluate(entries, as_of)
    findings.extend(results)
    errors = sum(f.severity == 'error' for f in findings)
    warnings = sum(f.severity == 'warn' for f in findings)
    lines = ['%s %s: %s' % (f.check, f.severity, f.message) for f in findings]
    lines.append('summary: %d entries, %d bad, %d periods, %d errors, %d warnings' % (total, total - len(entries), periods, errors, warnings))
    return lines, 1 if errors else 0


def main(argv: List[str], stdout: Optional[TextIO] = None, stderr: Optional[TextIO] = None) -> int:
    stdout = stdout if stdout is not None else sys.stdout
    stderr = stderr if stderr is not None else sys.stderr
    path = None
    as_of = None
    seen = False
    reason = None
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == '--as-of':
            if seen or i + 1 == len(argv):
                reason = '--as-of needs one YYYY-MM-DD date'
                break
            seen = True
            i += 1
            as_of = parse_date(argv[i])
            if as_of is None:
                reason = '--as-of %s is not a YYYY-MM-DD date' % argv[i]
                break
        elif arg.startswith('-') or path is not None:
            reason = 'unexpected argument ' + arg
            break
        else:
            path = arg
        i += 1
    if reason is None and path is None:
        reason = 'no FILE.json given'
    if reason is not None:
        stderr.write('facts-asof-check: %s\n%s\n' % (reason, USAGE))
        return 2
    try:
        with open(path, 'rb') as stream:
            data = stream.read()
    except OSError:
        stderr.write('facts-asof-check: cannot read %s\n' % path)
        return 2
    try:
        lines, code = run(data, as_of)
    except InputError as exc:
        stderr.write('facts-asof-check: %s: %s\n' % (path, exc))
        return 2
    for line in lines:
        stdout.write(line + '\n')
    return code


def main_cli() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="backslashreplace")
    return main(sys.argv[1:])
