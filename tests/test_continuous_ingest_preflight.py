from copy import deepcopy
from datetime import date
import unittest

from app.services.continuous_ingest_preflight import (
    AssetIdentity, CALL, Existing, RESOLUTION, postgres_lookup, plan_continuous_ingest,
)

ROUND = date(2026, 12, 3)


def entry(file, n, source=RESOLUTION):
    canonical = "https://ceice.gva.es/documents/10/22/261203_" + file
    return {"identity": canonical, "sha256": str(n) * 64,
            "asset": {"canonical_url": canonical, "url": canonical + "?t=1",
                      "source_key": source[0], "source_url": source[1],
                      "asset_role": "pdf_candidate", "title": "Synthetic test",
                      "publication_date_text": None},
            "evidence": {"linked_url": canonical + "?t=1", "final_page_url": source[1]}}


def classify(item):
    if "_lis_mae_" in item["identity"]:
        return ("final_award_listing", "maestros")
    if "_lis_sec_" in item["identity"]:
        return ("final_award_listing", "secundaria_otros")
    return ("offered_positions", "continua")


def full_round():
    return [entry("lis_mae_R6P00P0.pdf", 1), entry("lis_sec_R6P00P0.pdf", 2),
            entry("pue_def.pdf", 3), entry("pue_prov.pdf", 4, CALL)]


def plan(items, lookup=lambda _url, _sha: Existing(), classifier=classify, full=True):
    return plan_continuous_ingest(items, round_date=ROUND, classify=classifier,
                                  lookup=lookup, require_complete_round=full)


def successful(asset, **extra):
    canonical, sha = asset["identity"], asset["sha256"]
    return Existing(**{"assets": (AssetIdentity(canonical, *RESOLUTION, "pdf_candidate", sha, "03/12/2026"),),
                       "version_known": True, "document_id": 1, "doc_family":"final_award_listing",
                       "list_scope": "maestros", "parsed": True,
                       "latest_parser": "final_award_listing_maestros_parser",
                       "latest_parse_status": "success", "latest_rows": 6, "stored_rows": 6, **extra})


class PlanningTests(unittest.TestCase):
    def test_new_full_round_is_isolated_only_with_count_requirements(self):
        decisions=plan(full_round())
        self.assertEqual([x.status for x in decisions], ["ready_for_isolated_replay"]*4)
        self.assertEqual(decisions[0].replay_counts, ("award_results", "award_assignments"))
        self.assertEqual(decisions[-1].replay_counts, ("offered_positions",))

    def test_incomplete_or_duplicate_round_does_not_query(self):
        def forbidden(*_): self.fail("failed preflight must not query or classify")
        first=full_round()[0]
        self.assertEqual(plan([first], forbidden, forbidden)[0].reason, "incomplete_or_ambiguous_round")
        self.assertEqual([d.status for d in plan([*full_round(), first], forbidden, forbidden)], ["review"]*5)

    def test_rejects_wrong_evidence_or_round(self):
        for key,value,reason in (
            ("source_url", "https://evil.invalid/", "unexpected_source_identity"),
            ("publication_date_text", "24/07/2025", "contradictory_publication_date"),
            ("url", "https://ceice.gva.es.evil.invalid/documents/a.pdf", "unapproved_official_url"),
        ):
            item=deepcopy(full_round()[0]); item["asset"][key]=value
            self.assertEqual(plan([item], full=False)[0].reason, reason)
        item=entry("pue_prov.pdf",1)
        self.assertEqual(plan([item], full=False)[0].reason, "unexpected_source_identity")
        item=entry("lis_mae_R6P00P0.pdf",1)
        d=plan_continuous_ingest([item],round_date=date(2026,12,4),classify=classify,
                                  lookup=lambda *_:Existing(),require_complete_round=False)[0]
        self.assertEqual(d.reason,"unmatched_round")

    def test_requires_matching_pdf_classification(self):
        item=full_round()[0]
        d=plan([item], classifier=lambda _: ("offered_positions", "continua"), full=False)[0]
        self.assertEqual(d.reason,"unexpected_pdf_classification")

    def test_ambiguous_document_blocks_other_replays_in_full_round(self):
        items=full_round()
        def classify_one_wrong(item):
            return ("unexpected","unexpected") if item is items[0] else classify(item)
        result=plan(items,classifier=classify_one_wrong)
        self.assertEqual([x.status for x in result],["review"]*4)
        self.assertEqual(result[0].reason,"unexpected_pdf_classification")
        self.assertEqual(result[1].reason,"round_contains_unresolved_document")

    def test_existing_success_noop_does_not_overwrite_old_date(self):
        item=full_round()[0]
        existing=successful(item)
        self.assertEqual(plan([item],lambda *_:existing,full=False)[0].status,"noop")
        self.assertIsNone(item["asset"]["publication_date_text"])

    def test_existing_parse_incomplete_fails_closed(self):
        item=full_round()[0]
        for extra in ({"parsed":False},{"document_id":None},{"latest_parse_status":"error"},
                      {"latest_parser":None},{"stored_rows":5},{"latest_rows":0},{"list_scope":"secundaria_otros"}):
            self.assertEqual(plan([item],lambda *_:successful(item,**extra),full=False)[0].reason,
                             "existing_parse_incomplete_or_conflicting")

    def test_conflicting_existing_assets_fail_closed(self):
        item=full_round()[0]
        sha=item["sha256"]
        canonical=item["identity"]
        existing=successful(item)
        conflicts=[
            (Existing((AssetIdentity(canonical,*RESOLUTION,"pdf_candidate","9"*64),)),
             "same_url_different_sha"),
            (successful(item,assets=(*existing.assets, AssetIdentity(canonical,*RESOLUTION,"pdf_candidate","9"*64))),
             "same_url_different_sha"),
            (successful(item,assets=(AssetIdentity(canonical,*CALL,"pdf_candidate",sha),)),
             "existing_source_identity_conflict"),
            (Existing((AssetIdentity(canonical+"2",*RESOLUTION,"pdf_candidate",sha),),True),
             "existing_unresolved_identity"),
        ]
        for snapshot,reason in conflicts:
            self.assertEqual(plan([item],lambda *_:snapshot,full=False)[0].reason,reason)

    def test_postgres_lookup_rejects_unsafe_snapshot_before_data_reads(self):
        class Cursor:
            def fetchone(self):return ("off","read committed")
        class Conn:
            calls=[]
            def execute(self,sql):
                self.calls.append(sql)
                return Cursor()
        conn=Conn()
        with self.assertRaisesRegex(ValueError,"consistent_read_only_snapshot_required"):
            postgres_lookup(conn,"ignored","a"*64)
        self.assertEqual(len(conn.calls),1)
