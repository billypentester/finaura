import pytest

from finura.evidence.enums import EVIDENCE_TRANSITIONS, EvidenceStatus
from finura.evidence.enums import can_transition as can_change_evidence
from finura.research.state import RUN_TRANSITIONS, TERMINAL_STATUSES, RunStatus
from finura.research.state import can_transition as can_change_run


def test_every_evidence_status_has_a_transition_rule() -> None:
    assert set(EVIDENCE_TRANSITIONS) == set(EvidenceStatus)


def test_no_evidence_status_transitions_to_itself() -> None:
    for status, targets in EVIDENCE_TRANSITIONS.items():
        assert status not in targets


def test_rejected_evidence_cannot_be_verified_without_review() -> None:
    assert not can_change_evidence(EvidenceStatus.REJECTED, EvidenceStatus.VERIFIED)
    assert can_change_evidence(EvidenceStatus.REJECTED, EvidenceStatus.PROVISIONAL)


def test_provisional_evidence_can_be_verified() -> None:
    assert can_change_evidence(EvidenceStatus.PROVISIONAL, EvidenceStatus.VERIFIED)


def test_every_run_status_has_a_transition_rule() -> None:
    assert set(RUN_TRANSITIONS) == set(RunStatus)


@pytest.mark.parametrize("terminal", sorted(TERMINAL_STATUSES))
def test_terminal_run_statuses_allow_no_transitions(terminal: RunStatus) -> None:
    assert RUN_TRANSITIONS[terminal] == frozenset()


def test_blocked_and_failed_runs_can_resume() -> None:
    assert can_change_run(RunStatus.BLOCKED, RunStatus.QUEUED)
    assert can_change_run(RunStatus.FAILED, RunStatus.QUEUED)


def test_queued_run_cannot_complete_without_running() -> None:
    assert not can_change_run(RunStatus.QUEUED, RunStatus.COMPLETED)


def test_every_non_terminal_run_can_be_cancelled() -> None:
    for status in set(RunStatus) - TERMINAL_STATUSES:
        assert can_change_run(status, RunStatus.CANCELLED), status
