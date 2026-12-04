#!/usr/bin/env python3
"""
Deterministic unit tests for trigger_pack (no model, no network).

These pin the signature pre-scan and the cross-turn self-repair pairing on a small synthetic episode,
so a future refactor of the staged pipeline cannot silently drop the quiet high-value events.
Run: python3 -I -m pytest tarski_dre/tests/test_trigger_pack.py   (or: python3 -I tarski_dre/tests/test_trigger_pack.py)
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # import the flat tarski_dre modules
import trigger_pack  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "mini_episode.jsonl")


def test_scan_ignores_non_prompts_and_matches_each_signature():
    cands = trigger_pack.scan(FIXTURE)
    by_ps = {}
    for c in cands:
        by_ps.setdefault(c["pseq"], set()).add(c["type"])

    # AI_RESPONSE (global_sequence 11) must never appear — scan is learner-prompts only.
    assert 11 not in by_ps

    # every signature family fires on the prompt built to carry it
    assert "learning_preference" in by_ps[10]
    assert "own_words_reexpression" in by_ps[10]
    assert "analogy" in by_ps[20]
    assert "challenging_ai" in by_ps[30]
    assert "self_correction" in by_ps[40]
    assert "procedure_reuse" in by_ps[50]

    # every candidate carries a traceable trigger + snippet (so a human can audit WHY it was forced in)
    for c in cands:
        assert c["why"].startswith("trigger:")
        assert c["trigger_snippet"].strip()


def test_self_repair_pairs_correction_to_prior_own_words():
    rels = trigger_pack.detect_self_repairs(FIXTURE)
    assert len(rels) == 1
    rel = rels[0]
    # the self-correction at P40 is paired to the earlier own-words self-explanation at P10,
    # NOT merely the adjacent prompt (P30) — this is the cross-turn repair the single-event scan misses.
    assert rel["correction_pseq"] == 40
    assert rel["before_pseq"] == 10
    assert rel["type"] == "self_repair"


if __name__ == "__main__":
    test_scan_ignores_non_prompts_and_matches_each_signature()
    test_self_repair_pairs_correction_to_prior_own_words()
    print("ok: trigger_pack deterministic tests passed")
