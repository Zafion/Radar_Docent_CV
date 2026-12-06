import unittest

from app.services.selective_runner import _source_pdf_basename


class SelectivePublisherFilenameTests(unittest.TestCase):
    def test_digest_staging_name_does_not_replace_official_maestros_basename(self):
        entry={"file":"doc-0c1a.pdf","asset":{
            "url":"https://ceice.gva.es/documents/162909733/418086107/261203_lis_mae_R6P00P0.pdf"}}
        self.assertEqual(_source_pdf_basename(entry),"261203_lis_mae_R6P00P0.pdf")

    def test_uuid_and_query_after_pdf_are_not_mistaken_for_filename(self):
        entry={"file":"doc-0c1a.pdf","asset":{
            "url":"https://ceice.gva.es/documents/162909733/418086107/261203_pue_def.pdf/cce933f?t=123"}}
        self.assertEqual(_source_pdf_basename(entry),"261203_pue_def.pdf")

    def test_opaque_url_remains_bound_to_validated_staging_name(self):
        entry={"file":"doc-0c1a.pdf","asset":{"url":"https://ceice.gva.es/document/123"}}
        self.assertEqual(_source_pdf_basename(entry),"doc-0c1a.pdf")
