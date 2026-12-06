"""Fail-closed availability assessment; does not change persistent records.

An absent match or an offered-position list is not evidence of current
availability. Promotion needs a separate reviewed evidence model and writer.
"""


def assess_position(*, quarantined, assignment_verified, historical_evidence):
    if any(type(value) is not bool for value in (quarantined, assignment_verified, historical_evidence)):
        raise ValueError('explicit_boolean_evidence_required')
    if quarantined:
        return 'quarantine'
    if assignment_verified:
        return 'awarded'
    if historical_evidence:
        return 'historical'
    return 'unknown'
