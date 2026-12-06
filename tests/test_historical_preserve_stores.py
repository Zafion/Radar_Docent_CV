import unittest
from unittest.mock import Mock

from app.services.parse_selection import selection_scope, selective_historical_selection
from app.storage.award_results_store import AwardResultsStore
from app.storage.offered_positions_store import OfferedPositionsStore
from app.storage.docent_bag_store import DocentBagStore
from app.storage.difficult_coverage_store import DifficultCoverageStore
from app.storage.non_docent_store import NonDocentStore


class HistoricalPreserveStoresTests(unittest.TestCase):
    def test_history_never_runs_replacement_queries(self):
        entry = {'document_id': 1, 'document_version_id': 2, 'sha256': 'a' * 64}
        for store_type, method in ((AwardResultsStore, 'clear_award_results_for_document'),
                                   (OfferedPositionsStore, 'clear_offered_positions_for_document'),
                                   (DocentBagStore, 'clear_for_document'),
                                   (DifficultCoverageStore, 'clear_for_document'),
                                   (NonDocentStore, 'clear_publication_rows')):
            for exists in (False, True):
                with self.subTest(store=store_type.__name__, exists=exists):
                    conn = Mock()
                    conn.execute.return_value.fetchone.return_value = (1,) if exists else None
                    store = store_type(conn)
                    call = (lambda: getattr(store, method)(publication_id=1)) if store_type is NonDocentStore else (lambda: getattr(store, method)(1))
                    with selection_scope(selective_historical_selection([entry])):
                        if exists:
                            with self.assertRaisesRegex(ValueError, 'requires?_reconciliation'):
                                call()
                        else:
                            call()
                    self.assertEqual(conn.execute.call_count, 1)
                    self.assertTrue(conn.execute.call_args.args[0].startswith('SELECT 1'))

    def test_existing_non_docent_publication_is_not_updated(self):
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = (1,)
        entry = {'document_id': 1, 'document_version_id': 2, 'sha256': 'a' * 64}
        with selection_scope(selective_historical_selection([entry])):
            with self.assertRaisesRegex(ValueError, 'requires_reconciliation'):
                NonDocentStore(conn).upsert_publication(staff_group_id=None, document_id=1,
                    publication_kind='test', publication_code=None, title='test', source_page_url=None,
                    document_url=None, publication_date_text=None, publication_date_iso=None,
                    status_text=None, notes=None)
        self.assertEqual(conn.execute.call_count, 1)
        self.assertTrue(conn.execute.call_args.args[0].startswith('SELECT 1'))
