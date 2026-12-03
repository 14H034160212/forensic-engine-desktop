#!/usr/bin/env python3
"""
Deterministic unit tests for authorship_guard (no model, no network).

Pins the rule: an authorship word ("independently", "derived", "mastered", ...) is allowed to stand only on a
P-number the VERIFY stage marked LEARNER_AUTHORED; on anything else it is neutralised and caveated in code.
Run: python3 -I -m pytest tarski_dre/tests/test_authorship_guard.py  (or run the file directly)
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import authorship_guard  # noqa: E402


def test_unproven_authorship_is_neutralised_and_caveated():
    status = {40: "UNPROVEN", 10: "LEARNER_AUTHORED"}
    text = ("The learner independently derived the formula in P40. "
            "The learner mastered the vector idea in P10.")
    guarded, audit = authorship_guard.guard_text(text, status)

    # P40 (UNPROVEN): the authorship claim must be removed and a provenance caveat appended.
    assert "independently" not in guarded
    assert "authorship not established" in guarded
    assert "Provenance:" in guarded
    assert len(audit) == 1 and audit[0]["pseqs"] == [40]

    # P10 (LEARNER_AUTHORED): a genuine authorship claim is left untouched.
    assert "mastered the vector idea in P10" in guarded


def test_missing_status_defaults_to_unproven():
    # a P-number the verifier never classified must be treated as UNPROVEN, not waved through.
    status = {}
    guarded, audit = authorship_guard.guard_text("Clearly authored by the learner in P77.", status)
    # the original claim ("Clearly authored by the learner") is neutralised; the only surviving
    # "authored" is inside the appended provenance caveat, not an un-caveated claim.
    assert "Clearly authored by the learner" not in guarded
    assert "authorship not established" in guarded
    assert len(audit) == 1 and audit[0]["pseqs"] == [77]


if __name__ == "__main__":
    test_unproven_authorship_is_neutralised_and_caveated()
    test_missing_status_defaults_to_unproven()
    print("ok: authorship_guard deterministic tests passed")
