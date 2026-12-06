import unittest

from app.services.recovery_position_policy import assess_position


class RecoveryPositionPolicyTests(unittest.TestCase):
    def test_no_assignment_never_implies_current_availability(self):
        self.assertEqual(assess_position(quarantined=False, assignment_verified=False,
                                         historical_evidence=False), 'unknown')
        self.assertEqual(assess_position(quarantined=False, assignment_verified=False,
                                         historical_evidence=True), 'historical')

    def test_quarantine_wins_and_award_requires_evidence(self):
        self.assertEqual(assess_position(quarantined=True, assignment_verified=True,
                                         historical_evidence=True), 'quarantine')
        self.assertEqual(assess_position(quarantined=False, assignment_verified=True,
                                         historical_evidence=True), 'awarded')

    def test_unknown_is_not_false_evidence(self):
        with self.assertRaises(ValueError):
            assess_position(quarantined=False, assignment_verified=None, historical_evidence=False)
