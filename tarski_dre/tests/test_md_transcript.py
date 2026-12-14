#!/usr/bin/env python3
"""
Deterministic unit test for the transcript .md importer (no model, no network).

Pins the parse of the Extractor's stripped transcript format: per-turn HTML-comment markers, provider from the
"AI Output — <provider>" header, prompts+replies -> ep['ai_turns'], and the honest provenance stance
(no doc inserts, so copy-vs-authorship is 0% / not verifiable).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import dre_core  # noqa: E402

MINI = """# Tarski — AI Learning Transcript

## 1. M001 — Session 01
### 1.1 Student Input
<!-- BEGIN STUDENT INPUT M001 -->
I think an LLM stores a scalar of size four per token.
<!-- END STUDENT INPUT M001 -->
### 1.2 AI Output — ChatGPT
<!-- BEGIN AI OUTPUT FOR M001 -->
Not quite — it's a vector, not a scalar.
<!-- END AI OUTPUT FOR M001 -->

## 2. M002 — Session 01
### 2.2 AI Output — Claude — recovery (separate chat) (M003)
<!-- BEGIN STUDENT INPUT M002 -->
My mistake, yes it's clearly a vector. Think of it like knowing every part of a car.
<!-- END STUDENT INPUT M002 -->
<!-- BEGIN AI OUTPUT FOR M002 -->
Good analogy.
<!-- END AI OUTPUT FOR M002 -->
"""


def test_parse_md_transcript():
    ep = dre_core.parse_md_transcript(MINI)
    prompts = [t for t in ep["ai_turns"] if t["role"] == "prompt"]
    responses = [t for t in ep["ai_turns"] if t["role"] == "response"]
    assert len(prompts) == 2 and len(responses) == 2
    # order + marker-id preserved for traceability
    assert prompts[0]["mid"] == "M001" and prompts[1]["mid"] == "M002"
    assert prompts[0]["seq"] < responses[0]["seq"] < prompts[1]["seq"]
    # provider parsed, and a messy header ("Claude — recovery (…) (M003)") cleans to just "Claude"
    assert prompts[0]["provider"] == "ChatGPT"
    assert responses[1]["provider"] == "Claude"
    # admission gate will pass (recognised kinds), and there is no document provenance
    assert ep["kinds"]["AI_PROMPT"] == 2 and ep["kinds"]["AI_RESPONSE"] == 2
    assert ep["doc_inserts"] == [] and ep["transfers"] == 0
    assert ep["import_format"] == "md_transcript"
    # observations build, and transcription-vs-authorship is honestly 0% (no transfer evidence)
    obs = dre_core.derive_observations(ep)
    tva = next(o for o in obs if o["observation_id"] == "OBS.TRANSCRIPTION_VS_AUTHORSHIP")
    assert tva["transfer_fraction"] == 0.0
    proms = next(o for o in obs if o["observation_id"] == "OBS.PROMPTS")
    assert len(proms["prompt_texts"]) == 2


if __name__ == "__main__":
    test_parse_md_transcript()
    print("ok: md transcript importer test passed")
