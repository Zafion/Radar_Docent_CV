import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from app.services.recovery_batch_receive import publish_batch
from app.services.selective_manifest import ManifestRejected


class BatchReceptionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.inbox, self.published = root / 'inbox', root / 'published'
        self.inbox.mkdir(mode=0o700)
        self.published.mkdir(mode=0o700)
        self.batch = self.inbox / 'batch1'
        self.batch.mkdir()
        self.stage = self.batch / 'selective_v3'
        self.stage.mkdir()
        pdf = b'%PDF-1.4 synthetic'
        html = b'<a href="/adj_int_mae.pdf">Maestros</a>'
        (self.stage / 'document.pdf').write_bytes(pdf)
        (self.stage / 'page.html').write_bytes(html)
        url = 'https://example.invalid/adj_int_mae.pdf'
        manifest = {'format': 'funkcionario.selective-technical.v3', 'entries': [{
            'identity': url, 'file': 'document.pdf', 'sha256': hashlib.sha256(pdf).hexdigest(),
            'size_bytes': len(pdf),
            'asset': {'source_key': 'synthetic', 'source_url': 'https://example.invalid/page',
                      'canonical_url': url, 'url': url, 'asset_role': 'pdf_candidate',
                      'title': 'Maestros', 'publication_date_text': None},
            'evidence': {'html_file': 'page.html', 'html_sha256': hashlib.sha256(html).hexdigest(),
                         'final_page_url': 'https://example.invalid/page', 'linked_url': url}}]}
        self.raw = json.dumps(manifest).encode()
        (self.batch / 'selective_v3_manifest.json').write_bytes(self.raw)
        self.sha = hashlib.sha256(self.raw).hexdigest()

    def tearDown(self):
        self.tmp.cleanup()

    def publish(self):
        return publish_batch(inbox=self.inbox, published=self.published,
                             batch_id='batch1', manifest_sha256=self.sha)

    def test_publish_and_repeated_id_cannot_overwrite(self):
        self.assertEqual(self.publish()['entries'], 1)
        published = self.published / 'batch1' / 'selective_v3' / 'document.pdf'
        self.assertEqual(published.read_bytes(), b'%PDF-1.4 synthetic')
        with self.assertRaises(FileExistsError):
            self.publish()
        self.assertEqual(published.read_bytes(), b'%PDF-1.4 synthetic')

    def test_partial_and_wrong_hash_do_not_publish(self):
        (self.stage / 'document.pdf').write_bytes(b'partial')
        with self.assertRaises(ManifestRejected):
            self.publish()
        self.assertFalse((self.published / 'batch1').exists())
        (self.stage / 'document.pdf').write_bytes(b'%PDF-1.4 synthetic')
        self.sha = '0' * 64
        with self.assertRaises(ManifestRejected):
            self.publish()
        self.assertFalse((self.published / 'batch1').exists())

    def test_symlink_and_unexpected_files_are_rejected(self):
        (self.stage / 'document.pdf').unlink()
        (self.stage / 'document.pdf').symlink_to('/dev/null')
        with self.assertRaises(ManifestRejected):
            self.publish()
        self.assertFalse((self.published / 'batch1').exists())

    def test_private_parent_required(self):
        self.published.chmod(0o755)
        with self.assertRaisesRegex(ValueError, 'private_owned_directory_required'):
            self.publish()
