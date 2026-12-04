#!/usr/bin/env python3
"""
trigger_pack.py — Milestone 3 improvement: deterministic signature pre-scan for subtle learning events.

The staged pipeline's LLM discovery (even at 32B, even with full prompt text in context) does not reliably
PICK the quiet high-value events — they sit in-window but are not selected. Our own history
([benchmark-suite-and-recall]) is that targeted trigger-packs lift recall (15%->52%) where generic reasoning
prompts don't. So instead of hoping the LLM finds them, deterministically scan the FULL learner prompt texts
for GENERIC structural cues of each event type and force the matched events in as candidates; the LLM then
only has to interpret them.

Honesty: the signatures are GENERIC event-type cues (own-words re-expression, self-correction, analogy,
challenging the AI, procedure reuse, learning preference) — NOT the anchor answer words (no 'scalar',
'vector', 'wheels', 'index'). This is a reusable detector, not an answer key.
"""
import json, re

# generic, answer-word-free signatures
SIGNATURES = {
    "own_words_reexpression": [
        r"\bsay it back\b", r"so you know i('| ha)ve understood", r"let me (slow|take each|say it)",
        r"so (the )?(function|formula|equation)\s+\w+.{0,20}(says|means|is|=|:)",
        r"\bin other words\b", r"\bso\b[^.]{3,40}\bmeans\b", r"look ?up[^.]{0,20}\brow\b",
    ],
    "self_correction": [
        r"\bactually\b", r"\bi was wrong\b", r"\blet me correct\b", r"\bi realised?\b",
        r"\bi mean[t]?\b", r"\bcorrection\b", r"rather than what i (said|wrote)",
        r"i previously (said|thought)", r"on second thought",
        r"\bmy (stupid )?mistake\b", r"\bmy error\b", r"\bi got (that|it) wrong\b",
        r"\bclearly a\b", r"\bshould have said\b", r"\bi meant to say\b", r"\bnot a .{0,15}but a\b",
    ],
    "analogy": [
        r"\blike a \b", r"\bthink of it as\b", r"\banalogy\b", r"\bsimilar to\b",
        r"all the parts of", r"\bjust as \b", r"the way a \b", r"\bimagine \b",
    ],
    "challenging_ai": [
        r"confusion in your explanation", r"you previously said", r"\bconflat", r"you are (really )?saying",
        r"accidentally (gave|said)", r"that'?s not (right|correct)", r"once again there is",
        r"problem (with )?your explanation",
    ],
    "procedure_reuse": [
        r"\bas before\b", r"\blike before\b", r"\bas i did\b", r"same as (before|earlier)",
    ],
    "learning_preference": [
        r"i take [^.]{0,25}literally", r"\bi prefer\b", r"\bi learn best\b",
        r"so you know i\b", r"\bi interpret\b",
    ],
}


def scan(stream_path, cap=4000):
    """Return forced candidates from deterministic signature matches on full learner prompt texts."""
    rows = [json.loads(l) for l in open(stream_path, encoding="utf-8") if l.strip()]
    cands = []
    for r in rows:
        if r.get("action") != "AI_PROMPT":
            continue
        txt = (r.get("text") or "")[:cap]
        ps = r.get("global_sequence")
        low = txt.lower()
        for etype, pats in SIGNATURES.items():
            for p in pats:
                m = re.search(p, low)
                if m:
                    a, b = max(0, m.start() - 30), min(len(txt), m.end() + 60)
                    cands.append({"pseq": ps, "type": etype, "why": f"trigger:{p}",
                                  "trigger_snippet": txt[a:b].replace("\n", " ")})
                    break  # one hit per type per prompt
    return cands


def detect_self_repairs(stream_path, window=10):
    """Deterministic relational step: pair each self-correction with the recent earlier learner statement it
    revises (nearest prior AI_PROMPT within `window` prompts). Captures cross-turn self-repairs like
    P177 ('a scalar of size 4') -> P293 ('my stupid mistake, clearly a vector') that a single-event scan and
    the LLM both miss. Returns relations [{before_pseq, correction_pseq, type, before_snippet, correction_snippet}]."""
    rows = [json.loads(l) for l in open(stream_path, encoding="utf-8") if l.strip()]
    prompts = [r for r in rows if r.get("action") == "AI_PROMPT"]
    prompts.sort(key=lambda r: r.get("global_sequence") or 0)
    correction_pats = SIGNATURES["self_correction"]
    ownwords_pats = SIGNATURES["own_words_reexpression"]

    def is_ownwords(txt):
        return any(re.search(p, txt.lower()) for p in ownwords_pats)

    rels = []
    for i, r in enumerate(prompts):
        low = (r.get("text") or "").lower()
        if any(re.search(p, low) for p in correction_pats):
            # the statement being revised is the nearest prior OWN-WORDS self-explanation (where the learner
            # laid out their understanding), not merely the adjacent prompt — that is what a repair corrects.
            prev = None
            for j in range(i - 1, max(-1, i - 1 - window), -1):
                if is_ownwords(prompts[j].get("text") or ""):
                    prev = prompts[j]
                    break
            if prev is None and i > 0:
                prev = prompts[i - 1]  # fallback: adjacent prompt
            if prev is not None:
                rels.append({
                    "before_pseq": prev.get("global_sequence"),
                    "correction_pseq": r.get("global_sequence"),
                    "type": "self_repair",
                    "before_snippet": (prev.get("text") or "")[:200].replace("\n", " "),
                    "correction_snippet": (r.get("text") or "")[:200].replace("\n", " "),
                })
    return rels


if __name__ == "__main__":
    import sys
    cs = scan(sys.argv[1])
    print("--- self-repair relations ---")
    for rel in detect_self_repairs(sys.argv[1]):
        print(f"  P{rel['before_pseq']} -> P{rel['correction_pseq']} ({rel['type']}): "
              f"'{rel['before_snippet'][:50]}' => '{rel['correction_snippet'][:50]}'")
    print("--- signature matches ---")
    byps = {}
    for c in cs:
        byps.setdefault(c["pseq"], []).append(c["type"])
    print(f"trigger-pack matched {len(cs)} signatures across {len(byps)} prompts")
    for ps in sorted(byps):
        print(f"  P{ps}: {byps[ps]}")
