"""Identity check for a future isolated trial worker; no connections or writes.

The database administrator must first provision and verify a trusted
recovery_lab.instance_identity() function in the disposable clone. This module
does not authorize ingestion, set roles, or install that function.
"""
from dataclasses import dataclass
from pathlib import Path
import re


@dataclass(frozen=True)
class TrialIdentity:
    socket: str
    port: int
    database: str
    role: str
    data_directory: str
    system_identifier: str

    def __post_init__(self):
        if (not Path(self.socket).is_absolute() or not Path(self.data_directory).is_absolute()
                or self.port != 55467 or not re.fullmatch(r'pipeline_trial_[a-z0-9_]{1,40}', self.database)
                or not re.fullmatch(r'funk_lab_[a-z0-9_]{1,40}', self.role)
                or not re.fullmatch(r'[0-9]{1,20}', self.system_identifier)):
            raise ValueError('invalid_trial_identity')

    def verify(self, conn):
        """Call on every just-opened connection, before any other operation."""
        info = conn.info
        if (info.host != self.socket or str(info.port) != str(self.port)
                or info.dbname != self.database or info.user != self.role):
            raise PermissionError('trial_connection_parameters_mismatch')
        row = conn.execute('''SELECT current_database() AS database, current_user AS role,
            session_user AS session_role, current_setting('port') AS port,
            current_setting('listen_addresses') AS listening,
            current_setting('server_version_num') AS version,
            (SELECT data_directory FROM recovery_lab.instance_identity()) AS data_directory,
            (SELECT system_identifier::text FROM recovery_lab.instance_identity()) AS system_identifier,
            EXISTS(SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolsuper AND
                   pg_catalog.pg_has_role(current_user, r.oid, 'MEMBER')) AS superuser_member,
            (SELECT r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls
             FROM pg_catalog.pg_roles r WHERE r.rolname=current_user) AS elevated''').fetchone()
        if (row is None or row['database'] != self.database or row['role'] != self.role
                or row['session_role'] != self.role or row['port'] != str(self.port)
                or row['listening'] != '' or not 160000 <= int(row['version']) < 170000
                or row['data_directory'] != self.data_directory
                or row['system_identifier'] != self.system_identifier
                or row['superuser_member'] is not False or row['elevated'] is not False):
            conn.rollback()
            raise PermissionError('trial_server_identity_mismatch')
        conn.rollback()
