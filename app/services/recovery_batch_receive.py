"""Local reception of a v3 batch; never connects to a database or a server.

The uploader and receiver must be trusted local accounts. Protect the inbox
and published parents from untrusted writers; the manifest digest must arrive
through an independent approval channel. Partial inboxes may be resumed by
the transfer mechanism, but are not visible in published/.
"""
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import uuid

from app.services.remote_import_integrity import directory, regular, identity
from app.services.selective_manifest import validate_technical_manifest


def publish_batch(*, inbox, published, batch_id, manifest_sha256):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}', batch_id):
        raise ValueError('invalid_batch_id')
    if not re.fullmatch(r'[0-9a-f]{64}', manifest_sha256):
        raise ValueError('invalid_manifest_sha256')
    inbox, published = Path(inbox), Path(published)
    # Both parents are provisioned separately; never create or erase them.
    with directory(inbox) as in_fd, directory(published) as out_fd:
        for fd in (in_fd, out_fd):
            info = os.fstat(fd)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
                raise ValueError('private_owned_directory_required')
        lock = os.open('.receive.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600, dir_fd=out_fd)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if os.path.lexists(published / batch_id):
                raise FileExistsError('published_batch_exists')
            batch = inbox / batch_id
            with directory(batch) as batch_fd:
                with regular(batch_fd, 'selective_v3_manifest.json') as stream:
                    raw = stream.read(1024 * 1024 + 1)
                if len(raw) > 1024 * 1024:
                    raise ValueError('manifest_too_large')
                # Validate all paths, bytes, HTML links and the independent digest
                # before copying. Validation is repeated on the private copy.
                entries = validate_technical_manifest(batch / 'selective_v3', raw, manifest_sha256)
                if json.loads(raw).get('format') != 'funkcionario.selective-technical.v3':
                    raise ValueError('v3_required')
                private_name = '.receiving-' + uuid.uuid4().hex
                os.mkdir(private_name, 0o700, dir_fd=out_fd)
                private = published / private_name
                stage = private / 'selective_v3'
                stage.mkdir(mode=0o700)
                names = {e['file'] for e in entries} | {e['evidence']['html_file'] for e in entries}
                with directory(batch / 'selective_v3') as source_fd, directory(stage) as target_fd:
                    for name in sorted(names):
                        with regular(source_fd, name) as source:
                            before = identity(source)
                            target = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=target_fd)
                            with os.fdopen(target, 'wb') as output:
                                count = 0
                                for chunk in iter(lambda: source.read(1024 * 1024), b''):
                                    count += len(chunk)
                                    if count > before[2]:
                                        raise ValueError('source_grew_during_copy')
                                    output.write(chunk)
                                output.flush()
                                os.fsync(output.fileno())
                            if count != before[2] or identity(source) != before:
                                raise ValueError('source_changed_during_copy')
                    os.fsync(target_fd)
                validate_technical_manifest(stage, raw, manifest_sha256)
                with (private / 'selective_v3_manifest.json').open('xb') as output:
                    os.chmod(output.name, 0o600)
                    output.write(raw)
                    output.flush()
                    os.fsync(output.fileno())
                with directory(private) as private_fd:
                    os.fsync(private_fd)
                # The receiver's exclusive lock and private parent serialize
                # publishers. No producer may write into published/.
                os.rename(private_name, batch_id, src_dir_fd=out_fd, dst_dir_fd=out_fd)
                os.fsync(out_fd)
                return {'batch_id': batch_id, 'manifest_sha256': manifest_sha256,
                        'entries': len(entries), 'status': 'verified_published'}
        finally:
            os.close(lock)
