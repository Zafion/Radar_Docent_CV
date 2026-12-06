"""Plan changes for a validated continuous-round v3 batch without writing a DB.

A plan is not a completeness attestation, import authorization, or instruction
to publish. The caller must separately check official round coverage and verify
the document rows against independent expectations during isolated replay.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
import re
from typing import Callable
from urllib.parse import urlsplit


OFFICIAL = "ceice.gva.es"
BASE = "https://ceice.gva.es/es/web/rrhh-educacion/"
RESOLUTION = ("family_resolucion", BASE + "resolucion")
CALL = ("family_convocatoria_peticion_telematica",
        BASE + "convocatoria-y-peticion-telematica")
PDF = re.compile(
    r"/documents/[0-9]+/[0-9]+/"
    r"(?P<day>[0-9]{6})_(?P<kind>lis_mae_r[0-9]+p[0-9]+p[0-9]+|"
    r"lis_sec_r[0-9]+p[0-9]+p[0-9]+|pue_def|pue_prov)\.pdf",
    re.IGNORECASE | re.ASCII,
)
SHA = re.compile(r"[a-f0-9]{64}")


@dataclass(frozen=True)
class DocumentType:
    slot: str
    family: str
    scope: str
    parser: str
    source: tuple[str, str]
    replay_counts: tuple[str, ...]


def _award(slot: str, scope: str) -> DocumentType:
    return DocumentType(slot, "final_award_listing", scope,
                        f"final_award_listing_{scope}_parser", RESOLUTION,
                        ("award_results", "award_assignments"))


TYPES = {
    "lis_mae": _award("maestros", "maestros"),
    "lis_sec": DocumentType("secundaria", "final_award_listing", "secundaria_otros",
                             "final_award_listing_secundaria_parser", RESOLUTION,
                             ("award_results", "award_assignments")),
    "pue_def": DocumentType("puestos_definitivos", "offered_positions", "continua",
                              "offered_positions_parser", RESOLUTION, ("offered_positions",)),
    "pue_prov": DocumentType("puestos_provisionales", "offered_positions", "continua",
                               "offered_positions_parser", CALL, ("offered_positions",)),
}


@dataclass(frozen=True)
class AssetIdentity:
    canonical_url: str
    source_key: str
    source_url: str
    asset_role: str
    sha256: str | None
    publication_date_text: str | None = None


@dataclass(frozen=True)
class Existing:
    assets: tuple[AssetIdentity, ...] = ()
    version_known: bool = False
    document_id: int | None = None
    doc_family: str | None = None
    list_scope: str | None = None
    parsed: bool = False
    latest_parser: str | None = None
    latest_parse_status: str | None = None
    latest_rows: int | None = None
    stored_rows: int | None = None


@dataclass(frozen=True)
class Decision:
    sha256: str | None
    slot: str | None
    status: str
    reason: str
    replay_counts: tuple[str, ...] = ()


def _official_url(value, *, canonical=False):
    if not isinstance(value, str) or not value.startswith(f"https://{OFFICIAL}/"):
        raise ValueError("unapproved_official_url")
    if len(value) > 1024 or any(ord(char) < 33 or ord(char) > 126 for char in value):
        raise ValueError("unapproved_official_url")
    url = urlsplit(value)
    if (url.scheme != "https" or url.netloc != OFFICIAL or url.fragment
            or (canonical and url.query)):
        raise ValueError("unapproved_official_url")
    return url


def _metadata(entry, day: date):
    asset, evidence = entry["asset"], entry["evidence"]
    canonical = asset["canonical_url"]
    url = _official_url(canonical, canonical=True)
    linked = _official_url(asset["url"])
    if entry["identity"] != canonical or url.path != linked.path or evidence["linked_url"] != asset["url"]:
        raise ValueError("inconsistent_link_identity")
    match = PDF.fullmatch(url.path)
    if not match:
        raise ValueError("unsupported_filename")
    if match["day"] != day.strftime("%y%m%d"):
        raise ValueError("unmatched_round")
    raw_kind = match["kind"].lower()
    doc_type = TYPES[raw_kind[:7] if raw_kind.startswith("lis_") else raw_kind]
    if (asset["source_key"], asset["source_url"]) != doc_type.source:
        raise ValueError("unexpected_source_identity")
    if evidence["final_page_url"] != doc_type.source[1] or evidence.get("page_url", doc_type.source[1]) != doc_type.source[1]:
        raise ValueError("unexpected_evidence_source")
    if asset["asset_role"] != "pdf_candidate":
        raise ValueError("unexpected_asset_role")
    if not isinstance(asset["title"], str) or not asset["title"].strip():
        raise ValueError("missing_asset_title")
    # Some earlier manually attested manifests carried the date in this field.
    # This gate never considers it an independently confirmed publication date.
    if asset["publication_date_text"] not in (None, day.strftime("%d/%m/%Y")):
        raise ValueError("contradictory_publication_date")
    return doc_type, canonical


def _decide(entry, key, canonical, day, classify, lookup):
    sha = entry["sha256"]
    result = lambda status, reason, counts=(): Decision(sha, key.slot, status, reason, counts)
    classification = classify(entry)
    if classification != (key.family, key.scope):
        return result("review", "unexpected_pdf_classification")
    known = lookup(canonical, sha)
    if not isinstance(known, Existing):
        raise TypeError("lookup_must_return_existing")
    if any(row.canonical_url == canonical and row.sha256 not in (None, sha) for row in known.assets):
        return result("review", "same_url_different_sha")
    exact = [row for row in known.assets if row.canonical_url == canonical and row.sha256 == sha]
    if exact:
        # Distinct repeated observations of the same stable identity are valid.
        # A None date vs. a same-round legacy date is not a metadata override.
        if (not known.version_known
            or any((row.source_key, row.source_url) != key.source or row.asset_role != "pdf_candidate"
                   or row.publication_date_text not in (None, day.strftime("%d/%m/%Y"))
                   for row in exact)):
            return result("review", "existing_source_identity_conflict")
        complete = (type(known.document_id) is int and known.document_id > 0 and known.parsed is True
                    and (known.doc_family, known.list_scope) == (key.family, key.scope)
                    and known.latest_parser == key.parser and known.latest_parse_status == "success"
                    and type(known.latest_rows) is int and known.latest_rows > 0
                    and type(known.stored_rows) is int and known.latest_rows == known.stored_rows)
        return (result("noop", "existing_successful_parse") if complete
                else result("review", "existing_parse_incomplete_or_conflicting"))
    if known.version_known or known.assets:
        return result("review", "existing_unresolved_identity")
    return result("ready_for_isolated_replay", "new_official_supported_document", key.replay_counts)


def plan_continuous_ingest(entries, *, round_date: date, classify: Callable, lookup: Callable,
                           require_complete_round: bool = True) -> tuple[Decision, ...]:
    """Route v3 entries after their bytes and HTML links have been validated.

    `classify(entry)` returns a (family, scope) tuple. `lookup(url, sha)`
    returns an Existing snapshot. Never route a partial batch as a full round.
    Set require_complete_round=False only for an isolated diagnostic sample.
    A replay must check the listed counts against the PDF with an independent
    row-count expectation; parse success alone does not establish completeness.
    """
    if type(round_date) is not date or not 2000 <= round_date.year < 2100:
        raise ValueError("invalid_round_date")
    entries = tuple(entries)
    if not 1 <= len(entries) <= len(TYPES) * 2:
        raise ValueError("unexpected_batch_size")
    checked = []
    for entry in entries:
        sha = entry.get("sha256") if isinstance(entry, dict) else None
        if not isinstance(sha, str) or not SHA.fullmatch(sha):
            checked.append(Decision(None, None, "review", "invalid_digest"))
            continue
        try:
            kind, canonical = _metadata(entry, round_date)
        except (KeyError, TypeError):
            checked.append(Decision(sha, None, "review", "invalid_v3_metadata"))
        except ValueError as exc:
            checked.append(Decision(sha, None, "review", str(exc)))
        else:
            checked.append((entry, kind, canonical))
    valid = [item for item in checked if not isinstance(item, Decision)]
    slots = Counter(kind.slot for _, kind, _ in valid)
    sha_counts = Counter(entry["sha256"] for entry, _, _ in valid)
    bad_batch = (len(valid) != len(checked)
                 or any(count != 1 for count in (*slots.values(), *sha_counts.values()))
                 or (require_complete_round and len(slots) != len(TYPES)))
    if bad_batch:
        return tuple(item if isinstance(item, Decision) else
                     Decision(item[0]["sha256"], item[1].slot, "review", "incomplete_or_ambiguous_round")
                     for item in checked)
    decisions = tuple(_decide(entry, kind, canonical, round_date, classify, lookup)
                      for entry, kind, canonical in valid)
    if require_complete_round and any(item.status == "review" for item in decisions):
        return tuple(Decision(item.sha256, item.slot, "review", "round_contains_unresolved_document")
                     if item.status == "ready_for_isolated_replay" else item for item in decisions)
    return decisions


def classify_staged_entry(staging, entry, classifier):
    """Adapt the normal document classifier, using the official basename."""
    from pathlib import Path
    asset = entry["asset"]
    name = entry["file"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", name):
        raise ValueError("unsafe_pdf_filename")
    doc = classifier.classify(
        file_path=str(Path(staging) / name), original_filename=urlsplit(entry["identity"]).path.rsplit("/", 1)[-1],
        asset_title=asset["title"], asset_role=asset["asset_role"], source_key=asset["source_key"],
        source_label=None, section=None, publication_label=None, publication_date_text=None,
    )
    return doc.doc_family, doc.list_scope


def postgres_lookup(conn, canonical, sha):
    """Adapt a caller-owned repeatable-read, read-only snapshot; never commit."""
    settings = conn.execute("SELECT current_setting('transaction_read_only'), "
                            "current_setting('transaction_isolation')").fetchone()
    if not settings or tuple(settings) not in (("on", "repeatable read"), ("on", "serializable")):
        raise ValueError("consistent_read_only_snapshot_required")
    rows = conn.execute("""SELECT DISTINCT a.canonical_url, s.source_key, s.source_url, a.asset_role,
                v.sha256, a.publication_date_text
        FROM public.assets a JOIN public.sources s ON s.id=a.source_id
        LEFT JOIN public.document_versions v ON v.id=a.document_version_id
        WHERE a.canonical_url=%s OR a.document_version_id=(SELECT id FROM public.document_versions WHERE sha256=%s)
        LIMIT 101""", (canonical, sha)).fetchall()
    if len(rows) > 100:
        raise ValueError("too_many_existing_asset_identities")
    assets = tuple(AssetIdentity(*row) for row in rows)
    row = conn.execute("""SELECT d.id,d.doc_family,d.list_scope,d.parsed_at IS NOT NULL,
                p.parser_key,p.status,p.rows_extracted,
                CASE d.doc_family
                    WHEN 'final_award_listing' THEN (SELECT count(*) FROM public.award_results ar WHERE ar.document_id=d.id)
                    WHEN 'offered_positions' THEN (SELECT count(*) FROM public.offered_positions po WHERE po.document_id=d.id)
                END
        FROM public.document_versions v LEFT JOIN public.documents d ON d.document_version_id=v.id
        LEFT JOIN LATERAL (
          SELECT parser_key,status,rows_extracted FROM public.document_parse_runs
          WHERE document_version_id=v.id ORDER BY started_at DESC, id DESC LIMIT 1
        ) p ON true
        WHERE v.sha256=%s""", (sha,)).fetchone()
    return Existing(assets, True, *row) if row is not None else Existing(assets)
