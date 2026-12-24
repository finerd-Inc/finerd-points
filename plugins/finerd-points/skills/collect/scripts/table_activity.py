"""Assemble visible issuer activity pages offline for cardstore. No browser access."""
import argparse
import json
import re
from pathlib import Path

import cardstore as cs
import fpledger as fl


def assemble(pages, card, issuer, start, end, currency):
    cs.span(start, end)
    cs.slug(issuer)
    cs.require(re.fullmatch('[A-Z]{3}', currency), 'Invalid currency')
    rows, ranges, fingerprints = [], [], set()
    total = None
    for page in pages:
        cs.require(page['account'] == card and page['issuer'] == issuer and page['unit'] == currency
                   and page['requested'] == [start, end] and page['unfiltered'] is True,
                   'Different card, issuer, currency, dates or active filter')
        first, last, count = page['range']
        cs.require(all(type(i) is int for i in (first, last, count))
                   and first == len(rows) + 1 and first <= last <= count
                   and len(page['rows']) == last - first + 1 and total in (None, count),
                   'Non-contiguous pages or inconsistent issuer count')
        total = count
        chunk = []
        for raw in page['rows']:
            day, desc, amount, status = raw
            cs.span(day, day)
            cs.require(start <= day <= end and status in ('posted', 'pending') and isinstance(desc, str)
                       and re.fullmatch(r'-?\d{1,12}\.\d{2}', amount), 'Check row fields and signed decimal amount')
            clean = fl.clean_text(desc)
            cs.require(clean, 'Missing merchant')
            chunk.append(dict(date=day, description=clean, amount=str(cs.money(amount)), status=status))
        fingerprint = json.dumps(chunk, sort_keys=True)
        cs.require(fingerprint not in fingerprints, 'Repeated page contents. Review before importing.')
        fingerprints.add(fingerprint)
        rows.extend(chunk)
        ranges.append([first, last])
    cs.require(rows and len(rows) == total and pages[-1]['terminal'] is True,
               'Preserve checkpoints until the last page and all rows are available')
    activity = dict(source=issuer, section='activity', account=card, unit=currency,
                    method='visible-table', requested=[start, end], covered=[start, end],
                    state='complete', terminal=f'{total} of {total}', page_ranges=ranges, rows=rows)
    spec = dict(kind='activity', issuer=issuer, currency=currency, complete=True, row_count=total,
                **{'from': start, 'to': end})
    return activity, spec


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('folder', 'card', 'issuer', 'start', 'end', 'currency'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--confirm')
    parser.add_argument('pages', type=Path, nargs='+')
    a = parser.parse_args()
    root = Path(a.folder).expanduser().resolve()
    cards = cs.allowed(fl.load(root / 'ledger.json'))
    cs.require(a.card in cards, 'Unknown or unauthorized card')
    cs.require(all(p.is_file() and not p.is_symlink() for p in a.pages)
               and sum(p.stat().st_size for p in a.pages) <= cs.LIMIT, 'Invalid checkpoint files')
    pages = [json.loads(p.read_text(encoding='utf-8')) for p in a.pages]
    activity, spec = assemble(pages, a.card, a.issuer, a.start, a.end, a.currency)
    import tempfile
    with tempfile.TemporaryDirectory(dir=root / 'work') as tmp:
        src = Path(tmp) / 'activity.json'
        fl._atomic_write(src, activity)
        result = cs.import_file(root, cards[a.card], src, spec, a.confirm)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, IndexError, ArithmeticError, OSError, fl.LedgerError) as e:
        raise SystemExit(f'Activity pages not imported: {type(e).__name__}: {e}') from None
