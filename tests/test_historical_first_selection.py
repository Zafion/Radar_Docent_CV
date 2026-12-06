import unittest

from app.services.parse_selection import reason, selective_historical_selection, selection_scope
from app.services.document_parse_dispatcher import DocumentParseDispatcherService


class HistoricalFirstSelectionTests(unittest.TestCase):
    def setUp(self):
        self.entry = {'document_id': 10, 'document_version_id': 20, 'sha256': 'a' * 64}
        self.selection = selective_historical_selection([self.entry])
        self.row = dict(self.entry, doc_family='awards', ingest_intent='historical_import',
                        detection_intent='historical_import', latest_run_id=None, parsed_at=None,
                        corrected_url=None, delivery_hold_reason=None)

    def check(self):
        return reason(self.row, 'maestros', '0.4.0', self.selection)

    def test_first_historical_attempt_does_not_require_live_intent(self):
        self.assertIsNone(self.check())

    def test_unselected_prior_or_held_document_is_rejected(self):
        for field, value, expected in [('sha256', 'b' * 64, 'outside_explicit_historical_selection'),
                                       ('latest_run_id', 1, 'previous_attempt_requires_plan'),
                                       ('ingest_intent', 'live_new', 'historical_import_required'),
                                       ('delivery_hold_reason', 'review', 'correction_or_hold_requires_plan')]:
            with self.subTest(field=field):
                original = self.row[field]
                self.row[field] = value
                self.assertEqual(self.check(), expected)
                self.row[field] = original

    def test_global_matcher_is_forbidden_before_dispatch(self):
        with selection_scope(self.selection):
            with self.assertRaisesRegex(ValueError, 'global_matcher_forbidden'):
                DocumentParseDispatcherService().run(allow_global_matcher=True)
