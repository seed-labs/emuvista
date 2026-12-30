import unittest
from datetime import UTC, datetime, timedelta

from access import FILE_OVERLAP, advance, stamp


class LookbackTest(unittest.TestCase):
    def test_file_only_with_floor(self):
        t = datetime(2026, 12, 13, tzinfo=UTC)
        for app, expected in [('drive', 2), ('chat', 2), ('erp', 7), ('knowledge', 7)]:
            row = {'since': stamp(t), 'start': stamp(t), 'seen': {}}
            advance(app, row, [], t + timedelta(seconds=10), file_overlap=FILE_OVERLAP)
            self.assertEqual(row['since'], stamp(t + timedelta(seconds=expected)))
        old = {'since': stamp(t + timedelta(seconds=7)), 'start': stamp(t), 'seen': {}}
        advance('drive', old, [], t + timedelta(seconds=11), file_overlap=FILE_OVERLAP)
        self.assertEqual(old['since'], stamp(t + timedelta(seconds=7)))

    def test_late_delivery_is_not_duplicated(self):
        t = datetime(2026, 12, 13, tzinfo=UTC)
        line = b'- - - [13/Dec/2026:00:00:01 +0000] "GET /orders HTTP/1.1" 200 40'
        for lookback, expected in [(None, 0), (FILE_OVERLAP, 1)]:
            row = {'since': stamp(t), 'start': stamp(t), 'seen': {}}
            advance('drive', row, [], t + timedelta(seconds=5), file_overlap=lookback)
            for tick, n in [(6, expected), (7, 0)]:
                visits, _ = advance('drive', row, [line], t + timedelta(seconds=tick), file_overlap=lookback)
                self.assertEqual(len(visits), n)
