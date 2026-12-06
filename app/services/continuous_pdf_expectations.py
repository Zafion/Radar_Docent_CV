"""Independent, aggregate-only source counts for regular continuous PDFs.

Poppler is deliberately independent of the pypdf-based production parsers.
Only the known regular layouts are accepted. This module never writes to the
database and never returns extracted lines, names, IDs, or any row payload.
"""
from collections import Counter
import hashlib
import os
from pathlib import Path
import re
import selectors
import stat
import subprocess
import time

STATUSES=("Adjudicat","No adjudicat","Ha participat","No ha participat","Desactivat")
SLOT_MODES={"maestros":"award","secundaria":"award",
            "puestos_definitivos":"positions","puestos_provisionales":"positions"}
_STATUS=re.compile(r"(?:^|[ \t]{2,})("
                   + "|".join(re.escape(s) for s in sorted(STATUSES,key=len,reverse=True))
                   + r")(?=[ \t]{2,}|$)")
_CENTER=re.compile(r"[ \t]-[ \t]+[0-9]{2}[0-9A-Z]{6}[ \t]+-[ \t]",re.I)
_BINARY="/usr/bin/pdftotext"
_LIMIT=64*1024**2


def _scan(text, mode):
    if mode=="award":
        result=Counter()
        for line in text.splitlines():
            matches=list(_STATUS.finditer(line))
            if len(matches)>1:
                raise ValueError("ambiguous_source_status_layout")
            if matches:
                result[matches[0].group(1)]+=1
        if not result:
            raise ValueError("source_status_layout_unknown_or_empty")
        return {"rows":sum(result.values()),"assignments":result["Adjudicat"],
                "by_status":{k:result[k] for k in STATUSES}}
    if mode=="positions":
        count=0
        for line in text.splitlines():
            found=len(_CENTER.findall(line))
            if found>1:
                raise ValueError("ambiguous_source_position_layout")
            count+=found
        if not count:
            raise ValueError("source_position_layout_unknown_or_empty")
        return {"rows":count}
    raise ValueError("unsupported_source_layout")


def _extract(path, mode):
    deadline=time.monotonic()+70
    data=bytearray()
    with subprocess.Popen([_BINARY,mode,"-enc","UTF-8",str(path),"-"],
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,stdin=subprocess.DEVNULL,
                          env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","HOME":"/nonexistent"}) as p:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(p.stdout,selectors.EVENT_READ)
                while True:
                    left=deadline-time.monotonic()
                    if left<=0 or not selector.select(left):
                        raise ValueError("independent_pdf_read_timeout")
                    chunk=os.read(p.stdout.fileno(),min(1024**2,_LIMIT-len(data)+1))
                    if not chunk:break
                    data.extend(chunk)
                    if len(data)>_LIMIT:
                        raise ValueError("independent_pdf_output_limit")
            if p.wait(timeout=max(1,deadline-time.monotonic())):
                raise ValueError("independent_pdf_read_failed")
        finally:
            if p.poll() is None:p.kill();p.wait(timeout=5)
    return data.decode("utf-8","strict")


def source_expectation(path, *, slot, expected_sha256):
    path=Path(path)
    if slot not in SLOT_MODES or not re.fullmatch(r"[a-f0-9]{64}",expected_sha256):
        raise ValueError("unsupported_pdf_attestation")
    before=path.lstat()
    if not stat.S_ISREG(before.st_mode) or not 1<=before.st_size<=36*1024**2:
        raise ValueError("source_pdf_not_private_regular_input")
    def verify():
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,"rb") as stream:
            st=os.fstat(stream.fileno())
            if (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)!=(
                before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns):
                raise ValueError("source_pdf_changed")
            if hashlib.file_digest(stream,"sha256").hexdigest()!=expected_sha256:
                raise ValueError("source_pdf_digest_mismatch")
    verify()
    raw=_scan(_extract(path,"-raw"),SLOT_MODES[slot])
    layout=_scan(_extract(path,"-layout"),SLOT_MODES[slot])
    verify()
    if raw!=layout:
        raise ValueError("independent_pdf_views_disagree")
    return {"slot":slot,"sha256":expected_sha256,**raw,"independent_reader":"poppler_raw_and_layout"}


def require_persisted_counts(expected, actual):
    """Call before promotion; stored counts only, no person records."""
    keys=("rows","assignments","by_status") if expected.get("slot") in ("maestros","secundaria") else ("rows",)
    if any(expected.get(key)!=actual.get(key) for key in keys):
        raise ValueError("stored_counts_do_not_match_official_pdf")
    if len(keys)==1 and actual.get("unexpected_availability")!=0:
        raise ValueError("stored_positions_have_unverified_availability")
