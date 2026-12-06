from datetime import date
import hashlib
import unittest

from app.services.continuous_round_coverage import CALL, RESOLUTION, Capture, audit_round


ROUND = date(2026, 12, 3)
DOC_ROOT = 'https://ceice.gva.es/documents/162909733/418086107/'
MAE = DOC_ROOT + '261203_lis_mae_R6P00P0.pdf'
SEC = DOC_ROOT + '261203_lis_sec_R6P00P0.pdf'
DEF = DOC_ROOT + '261203_pue_def.pdf'
PROV = DOC_ROOT + '261203_pue_prov.pdf'
SHA = 'a' * 64


def capture(url, links):
    content = ('<html>' + ''.join(f'<a href="{link}">PDF</a>' for link in links)
               + '</html>').encode()
    return Capture(url, content, hashlib.sha256(content).hexdigest())


def entry(url, page=RESOLUTION, sha=SHA):
    return {'identity': url, 'sha256': sha, 'asset': {'source_url': page,
             'url': url, 'canonical_url': url}, 'evidence': {'final_page_url': page,
             'linked_url': url}}


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.captures = {RESOLUTION: capture(RESOLUTION, [MAE, SEC, DEF]),
                         CALL: capture(CALL, [PROV])}
        self.all_four = [entry(MAE), entry(SEC), entry(DEF), entry(PROV, CALL)]

    def test_actual_named_pilot_scope_not_full_round(self):
        report = audit_round(ROUND, self.captures, self.all_four[:-1])
        self.assertEqual(report['status'], 'ROUND_COVERAGE_REVIEW')
        self.assertEqual(report['reasons'], [
            {'code': 'missing_manifest_entry', 'role': 'puestos_provisionales'}])
        self.assertFalse(report['authorizes_import'])

    def test_complete_known_patterns_but_not_import_authority(self):
        report = audit_round(ROUND, self.captures, self.all_four)
        self.assertEqual(report['status'], 'ROUND_COVERAGE_VERIFIED')
        self.assertFalse(report['authorizes_import'])
        self.assertTrue(all(x['state'] == 'covered' for x in report['roles'].values()))

    def test_two_distinct_maestros_hrefs_fail_closed(self):
        self.captures[RESOLUTION] = capture(RESOLUTION, [MAE, MAE + '?t=123', SEC, DEF])
        report = audit_round(ROUND, self.captures, self.all_four)
        self.assertIn({'code': 'ambiguous_official_links', 'role': 'maestros'}, report['reasons'])

    def test_same_href_mirrored_is_not_a_second_document(self):
        self.captures[CALL] = capture(CALL, [MAE, PROV])
        self.assertEqual(audit_round(ROUND, self.captures, self.all_four)['status'],
                         'ROUND_COVERAGE_VERIFIED')

    def test_correct_basename_at_wrong_exact_url_is_rejected(self):
        wrong = MAE.replace('/418086107/', '/418086109/')
        report = audit_round(ROUND, self.captures, [entry(wrong), *self.all_four[1:]])
        self.assertIn({'code': 'manifest_url_mismatch', 'role': 'maestros'}, report['reasons'])

    def test_changed_pdf_digest_needs_review(self):
        report = audit_round(ROUND, self.captures, self.all_four, {MAE: 'b' * 64})
        self.assertIn({'code': 'known_url_digest_changed', 'role': 'maestros'}, report['reasons'])

    def test_provisional_only_on_other_page_does_not_pass(self):
        self.captures = {RESOLUTION: capture(RESOLUTION, [MAE, SEC, DEF, PROV]),
                         CALL: capture(CALL, [])}
        report = audit_round(ROUND, self.captures, self.all_four)
        self.assertIn({'code': 'link_not_on_designated_page', 'role': 'puestos_provisionales'}, report['reasons'])

    def test_missing_or_changed_capture_rejected(self):
        with self.assertRaisesRegex(ValueError, 'both_round_captures_required'):
            audit_round(ROUND, {RESOLUTION: self.captures[RESOLUTION]}, self.all_four)
        self.captures[CALL] = Capture(CALL, b'<html></html>', self.captures[CALL].sha256)
        with self.assertRaisesRegex(ValueError, 'unverified_round_html_capture'):
            audit_round(ROUND, self.captures, self.all_four)

    def test_external_mirror_is_not_authoritative(self):
        alternate = MAE.replace('ceice.gva.es', 'outside.example')
        self.captures[RESOLUTION] = capture(RESOLUTION, [MAE, alternate, SEC, DEF])
        report = audit_round(ROUND, self.captures, self.all_four)
        self.assertIn({'code': 'untrusted_round_link', 'role': 'maestros'}, report['reasons'])

    def test_other_round_and_unrelated_resolution_do_not_count(self):
        self.captures[RESOLUTION] = capture(RESOLUTION, [MAE, SEC, DEF,
                       DOC_ROOT + '261203_resolucion.pdf', MAE.replace('261203', '261201')])
        self.assertEqual(audit_round(ROUND, self.captures, self.all_four)['status'],
                         'ROUND_COVERAGE_VERIFIED')
