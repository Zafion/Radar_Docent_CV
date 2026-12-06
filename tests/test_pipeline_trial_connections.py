import os
import unittest
from unittest.mock import Mock, patch

from app.services.pipeline_trial_identity import TrialIdentity
from app.storage import db


class TrialConnectionsTests(unittest.TestCase):
    def setUp(self):
        self.identity=TrialIdentity('/tmp/funk-socket',55467,'pipeline_trial_01',
                                    'funk_lab_importer','/work/data','12345')
        self.dsn='host=/tmp/funk-socket port=55467 dbname=pipeline_trial_01 user=funk_lab_importer'

    def test_each_store_connection_is_checked_and_raw_and_pool_are_denied(self):
        first, second = Mock(), Mock()
        with patch.dict(os.environ, {}, clear=True), patch.object(db.psycopg,'connect',side_effect=[first,second]), \
             patch.object(TrialIdentity,'verify') as verify:
            with db.trial_connections(self.dsn,self.identity):
                self.assertIs(db.get_connection()._conn,first)
                self.assertIs(db.get_connection()._conn,second)
                with self.assertRaisesRegex(RuntimeError,'raw_connection_forbidden'):db.get_raw_connection()
                with self.assertRaisesRegex(RuntimeError,'pool_forbidden'):db.get_pool()
                with self.assertRaisesRegex(RuntimeError,'verifier_override_forbidden'):
                    with db.verified_connections(lambda connection: None):pass
        self.assertEqual(verify.call_count,2)

    def test_wrong_database_is_rejected_before_connect(self):
        with patch.dict(os.environ,{},clear=True), patch.object(db.psycopg,'connect') as connect:
            with self.assertRaises(ValueError):
                with db.trial_connections(self.dsn.replace('pipeline_trial_01','radar_docent_cv'),self.identity):pass
            connect.assert_not_called()

    def test_failed_identity_closes_connection(self):
        conn=Mock()
        with patch.dict(os.environ,{},clear=True), patch.object(db.psycopg,'connect',return_value=conn), \
             patch.object(TrialIdentity,'verify',side_effect=PermissionError):
            with db.trial_connections(self.dsn,self.identity):
                with self.assertRaises(PermissionError):db.get_connection()
        conn.close.assert_called_once()
