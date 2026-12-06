import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.services.document_classifier import DocumentClassifierService
from app.services.historical_batch_reconcile import plan_document_award_rows
from scripts.fetch_ceice_remote import prepare_batch_directory


class RecoveryCheckpointTests(unittest.TestCase):
    def test_continuous_list_filenames_classify_by_scope(self):
        for marker, scope in (("mae", "maestros"), ("sec", "secundaria_otros")):
            with self.subTest(scope=scope):
                classifier = DocumentClassifierService()
                with patch.object(classifier, "_read_pdf_preview", return_value=""):
                    result = classifier.classify(
                        file_path="/synthetic.pdf",
                        original_filename=f"260101_lis_{marker}_r1p1p1__abcdef.pdf",
                        asset_title=None, asset_role="pdf_candidate",
                        source_key="synthetic", source_label=None, section=None,
                        publication_label=None, publication_date_text=None,
                    )
                self.assertEqual((result.doc_family, result.list_scope),
                                 ("final_award_listing", scope))

    def test_conflicting_shared_ordinal_prevents_apparent_addition(self):
        existing = dict(source_id=1, order_number=1, raw_block_text="original",
                        status="not_awarded", body_code="X", specialty_code="Y")
        changed = dict(existing, source_id=2, raw_block_text="shifted")
        apparent_new = dict(existing, source_id=3, order_number=2)
        plan = plan_document_award_rows([existing], [changed, apparent_new])
        actions = {action["source_id"]: action for action in plan["actions"]}
        self.assertEqual(actions[2]["category"], "C")
        self.assertEqual(actions[3]["reason"], "document_has_identity_conflicts")
        self.assertEqual(actions[3]["category"], "E")

    def test_fetch_batches_refuse_to_replace_earlier_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            batch = prepare_batch_directory(root, "first")
            evidence = batch / "evidence"
            evidence.write_text("synthetic")
            with self.assertRaises(FileExistsError):
                prepare_batch_directory(root, "first")
            self.assertEqual(evidence.read_text(), "synthetic")
            self.assertNotEqual(batch, prepare_batch_directory(root, "second"))
