import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from app.services.pipeline_trial_identity import TrialIdentity


class TrialIdentityTests(unittest.TestCase):
    def setUp(self):
        self.policy = TrialIdentity('/tmp/funk-lab-socket', 55467, 'pipeline_trial_01',
                                    'funk_lab_importer', '/work/data', '12345')
        self.conn = Mock()
        self.conn.info = SimpleNamespace(host=self.policy.socket, port=55467,
                                         dbname=self.policy.database, user=self.policy.role)
        self.row = {'database':self.policy.database, 'role':self.policy.role,
                    'session_role':self.policy.role, 'port':'55467', 'listening':'',
                    'version':'160015', 'data_directory':'/work/data',
                    'system_identifier':'12345', 'superuser_member':False, 'elevated':False}
        self.conn.execute.return_value.fetchone.return_value = self.row

    def test_accepts_only_matching_identity(self):
        self.policy.verify(self.conn)
        self.conn.rollback.assert_called_once()

    def test_refuses_baseline_or_production_and_privileged_roles(self):
        for database in ('baseline', 'radar_docent_cv', 'radar_docent_cv_recovered_20261126'):
            with self.subTest(database=database), self.assertRaises(ValueError):
                TrialIdentity('/tmp/s', 55467, database, 'funk_lab_importer', '/work/data', '12345')
        for role in ('postgres', 'baseline_owner', 'funkcionario_reader'):
            with self.subTest(role=role), self.assertRaises(ValueError):
                TrialIdentity('/tmp/s', 55467, 'pipeline_trial_01', role, '/work/data', '12345')

    def test_changed_server_role_and_network_rejected(self):
        for key, value in [('data_directory','/other'), ('system_identifier','999'),
                           ('role','other'), ('session_role','other'), ('listening','localhost'),
                           ('port','5432'), ('superuser_member',True), ('elevated',True)]:
            with self.subTest(key=key):
                before = self.row[key]
                self.row[key] = value
                with self.assertRaises(PermissionError):
                    self.policy.verify(self.conn)
                self.row[key] = before

    def test_libpq_target_mismatch_stops_before_query(self):
        self.conn.info.dbname = 'radar_docent_cv'
        with self.assertRaises(PermissionError):
            self.policy.verify(self.conn)
        self.conn.execute.assert_not_called()


if __name__ == '__main__':
    unittest.main()
