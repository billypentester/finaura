from enum import StrEnum


class EvidenceStatus(StrEnum):
    """Lifecycle state of a stored piece of evidence (a document or a fact).

    ``missing`` is deliberately absent: it describes a required input that does
    not exist, so it is reported by data-quality checks, not stored on a record.
    """

    VERIFIED = "verified"
    PROVISIONAL = "provisional"
    CONFLICTED = "conflicted"
    STALE = "stale"
    REJECTED = "rejected"


# Allowed status changes. A rejected item can only be reopened for review
# (back to provisional); it can never jump straight to verified.
EVIDENCE_TRANSITIONS: dict[EvidenceStatus, frozenset[EvidenceStatus]] = {
    EvidenceStatus.PROVISIONAL: frozenset(
        {
            EvidenceStatus.VERIFIED,
            EvidenceStatus.CONFLICTED,
            EvidenceStatus.STALE,
            EvidenceStatus.REJECTED,
        }
    ),
    EvidenceStatus.VERIFIED: frozenset(
        {EvidenceStatus.CONFLICTED, EvidenceStatus.STALE, EvidenceStatus.REJECTED}
    ),
    EvidenceStatus.CONFLICTED: frozenset(
        {EvidenceStatus.VERIFIED, EvidenceStatus.PROVISIONAL, EvidenceStatus.REJECTED}
    ),
    EvidenceStatus.STALE: frozenset(
        {EvidenceStatus.VERIFIED, EvidenceStatus.PROVISIONAL, EvidenceStatus.REJECTED}
    ),
    EvidenceStatus.REJECTED: frozenset({EvidenceStatus.PROVISIONAL}),
}


def can_transition(current: EvidenceStatus, target: EvidenceStatus) -> bool:
    return target in EVIDENCE_TRANSITIONS[current]
