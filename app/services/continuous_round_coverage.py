"""Offline gate for the four core files in one explicitly selected CEICE round.

Run on independently attested HTML captures and technically validated v3
entries. The result is a coverage check, not proof of publication date, PDF
row completeness, or permission to write to the database.
"""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
import hashlib
import re
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup


RESOLUTION = 'https://ceice.gva.es/es/web/rrhh-educacion/resolucion'
CALL = 'https://ceice.gva.es/es/web/rrhh-educacion/convocatoria-y-peticion-telematica'
ROLE_PAGES = {
    'maestros': RESOLUTION,
    'secundaria': RESOLUTION,
    'puestos_definitivos': RESOLUTION,
    'puestos_provisionales': CALL,
}
STEMS = {
    'maestros': r'lis_mae(?:_[a-z0-9-]+)*',
    'secundaria': r'lis_sec(?:_[a-z0-9-]+)*',
    'puestos_definitivos': r'pue_def(?:_[a-z0-9-]+)*',
    'puestos_provisionales': r'pue_prov(?:_[a-z0-9-]+)*',
}
SHA256 = re.compile(r'[a-f0-9]{64}\Z')
MAX_HTML = 5 * 1024**2


@dataclass(frozen=True)
class Capture:
    final_url: str
    html: bytes
    sha256: str


def _official(url):
    u = urlsplit(url)
    return u.scheme == 'https' and u.netloc.lower() == 'ceice.gva.es' and not u.fragment


def _round_role(url, prefix):
    basename = unquote(urlsplit(url).path.rsplit('/', 1)[-1]).lower()
    for role, stem in STEMS.items():
        if re.fullmatch(prefix + '_' + stem + r'\.pdf', basename):
            return role
    return None


def _is_related_variant(url, prefix):
    basename = unquote(urlsplit(url).path.rsplit('/', 1)[-1]).lower()
    return bool(re.match(prefix + r'_(?:lis_(?:mae|sec)|pue_(?:def|prov))', basename))


def _capture_hrefs(page, capture):
    if (capture.final_url != page or not isinstance(capture.html, bytes)
        or not 1 <= len(capture.html) <= MAX_HTML or not SHA256.fullmatch(capture.sha256)
        or hashlib.sha256(capture.html).hexdigest() != capture.sha256):
        raise ValueError('unverified_round_html_capture')
    soup = BeautifulSoup(capture.html, 'html.parser')
    bases = soup.find_all('base', href=True)
    if len(bases) > 1:
        raise ValueError('ambiguous_round_html_base')
    base = urljoin(page, bases[0]['href']) if bases else page
    if not _official(base):
        raise ValueError('unofficial_round_html_base')
    return {urljoin(base, str(a['href'])) for a in soup.find_all('a', href=True)}


def audit_round(round_date: date, captures: Mapping[str, Capture],
                entries: Sequence[dict], known_versions: Mapping[str, str] | None = None) -> dict:
    """Compare exact hrefs independently of crawler results. No I/O or writes.

    A known URL with a different validated hash is a reviewable revision,
    not automatically a new or superseding document. Unknown URLs can pass
    coverage but still require provenance, parser and lifecycle checks.
    """
    if type(round_date) is not date or not 2000 <= round_date.year < 2100:
        raise ValueError('invalid_explicit_round_date')
    if set(captures) != {RESOLUTION, CALL}:
        raise ValueError('both_round_captures_required')
    known_versions = {} if known_versions is None else known_versions
    if any(not _official(url) or not SHA256.fullmatch(sha) for url, sha in known_versions.items()):
        raise ValueError('invalid_known_round_version')
    prefix = round_date.strftime('%y%m%d')
    links_by_page = {page: _capture_hrefs(page, cap) for page, cap in captures.items()}
    round_links = set().union(*links_by_page.values())
    expected = {role: set() for role in ROLE_PAGES}
    reasons = []
    for url in sorted(round_links):
        role = _round_role(url, prefix)
        if role is None:
            if _is_related_variant(url, prefix):
                reasons.append({'code': 'unrecognized_round_link'})
            continue
        if not _official(url) or not urlsplit(url).path.startswith('/documents/'):
            reasons.append({'code': 'untrusted_round_link', 'role': role})
            continue
        expected[role].add(url)

    grouped = {role: [] for role in ROLE_PAGES}
    for entry in entries:
        # CLI callers must also validate actual PDF+HTML bytes using the established
        # validator. The coverage API only consumes its returned entries.
        url = entry['identity']
        role = _round_role(url, prefix)
        if role is None:
            if _is_related_variant(url, prefix):
                reasons.append({'code': 'unrecognized_round_manifest_entry'})
            continue
        grouped[role].append(entry)

    roles = {}
    for role, page in ROLE_PAGES.items():
        urls = expected[role]
        matches = grouped[role]
        role_result = {'official_link_count': len(urls), 'manifest_entry_count': len(matches)}
        errors = []
        if not urls:
            errors.append('missing_official_link')
        if len(urls) > 1:
            errors.append('ambiguous_official_links')
        if not matches:
            errors.append('missing_manifest_entry')
        if len(matches) > 1:
            errors.append('ambiguous_manifest_entries')
        if len(urls) == 1:
            exact_url = next(iter(urls))
            role_result['url'] = exact_url
            if exact_url not in links_by_page[page]:
                errors.append('link_not_on_designated_page')
            if len(matches) == 1:
                entry = matches[0]
                asset = entry.get('asset') or {}
                evidence = entry.get('evidence') or {}
                sha = entry.get('sha256', '')
                if (entry['identity'] != exact_url or asset.get('canonical_url') != exact_url
                    or asset.get('url') != exact_url or evidence.get('linked_url') != exact_url):
                    errors.append('manifest_url_mismatch')
                if (evidence.get('final_page_url') != page
                    or evidence.get('page_url', page) != page
                    or asset.get('source_url') != page):
                    errors.append('manifest_source_mismatch')
                if not SHA256.fullmatch(sha):
                    errors.append('invalid_document_sha')
                else:
                    role_result['sha256'] = sha
                    if exact_url in known_versions and sha != known_versions[exact_url]:
                        errors.append('known_url_digest_changed')
        role_result['state'] = 'review' if errors else 'covered'
        roles[role] = role_result
        reasons.extend({'code': code, 'role': role} for code in errors)
    return {'status': 'ROUND_COVERAGE_VERIFIED' if not reasons else 'ROUND_COVERAGE_REVIEW',
            'round_date': round_date.isoformat(), 'roles': roles, 'reasons': reasons,
            'authorizes_import': False}
