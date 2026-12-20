import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared" / "lib"))
from table_activity import assemble


class TableTests(unittest.TestCase):
    def setUp(self):
        self.p = dict(issuer='bank', account='gold', unit='USD', requested=['2025-01-01', '2025-12-31'],
                      unfiltered=True, range=[1, 2, 3], terminal=False,
                      rows=[['2025-01-10', 'Store', '-10.50', 'posted']] * 2)
        self.q = dict(self.p, range=[3, 3, 3], terminal=True,
                      rows=[['2025-01-01', 'Payment', '21.00', 'posted']])

    def build(self, *pages):
        return assemble(pages, 'gold', 'bank', '2025-01-01', '2025-12-31', 'USD')

    def test_duplicates_and_signs(self):
        activity, spec = self.build(self.p, self.q)
        self.assertEqual(spec['row_count'], 3)
        self.assertEqual([x['amount'] for x in activity['rows']], ['-10.50', '-10.50', '21.00'])

    def test_gaps_and_scope(self):
        for change in [dict(terminal=False), dict(account='other'), dict(unit='EUR'), dict(unfiltered=False),
                       dict(range=[4, 4, 4]), dict(range=[2, 2, 3]), dict(range=[3, 3, 4]),
                       dict(rows=[['2024-12-31', 'Shop', '1.00', 'posted']])]:
            with self.assertRaises(ValueError):
                self.build(self.p, dict(self.q, **change))
        with self.assertRaises(ValueError):
            self.build(self.p)

    def test_page_repeated(self):
        with self.assertRaises(ValueError):
            self.build(dict(self.p, range=[1, 2, 4]), dict(self.p, range=[3, 4, 4], terminal=True))
