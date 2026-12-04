#!/usr/bin/env python3
"""
authorship_guard.py — Milestone 3, deterministic guard (no model).

The staged pipeline's VERIFY stage knows each finding's authorship_status (COPIED_NOT_AUTHORSHIP / UNPROVEN /
LEARNER_AUTHORED). A local 12B does not reliably honour that in prose — it still writes "independently",
"derived", "mastered" on events whose authorship is unproven. Rather than trust the model, enforce it in code:
scan the synthesised report sentence by sentence; where an authorship word co-occurs with a P-number whose
status is not LEARNER_AUTHORED, neutralise the authorship word and append an explicit caveat.

This is the project's principle applied to language: deterministic where we can verify, LLM only for narrative.

Usage: python3 -I authorship_guard.py --run_dir dre_runs/after_staged
Writes *_guarded.md next to the reports and prints the audit.
"""
import argparse, json, os, re

AUTHORSHIP = r"\b(independently|on their own|derived|mastered|constructed|self-derived|authored)\b"


def status_by_pseq(trace):
    out = {}
    for v in trace.get("verified", []):
        out[v.get("pseq")] = v.get("authorship_status", "UNPROVEN")
    return out


def guard_text(text, status):
    audit = []

    def fix(sentence):
        pnums = [int(n) for n in re.findall(r"\bP(\d{1,4})\b", sentence)]
        unproven = [p for p in pnums if status.get(p, "UNPROVEN") != "LEARNER_AUTHORED"]
        if unproven and re.search(AUTHORSHIP, sentence, re.I):
            audit.append({"pseqs": unproven, "before": sentence.strip()[:160]})
            s = re.sub(AUTHORSHIP, "[observed action — authorship not established]", sentence, flags=re.I)
            if "authorship not established" in s and "caveat" not in s:
                s = s.rstrip() + " (Provenance: no evidence the learner authored this; could be copied/typed — not proof of understanding.)"
            return s
        return sentence

    # split on sentence/bullet boundaries, keep structure
    parts = re.split(r"(\n|(?<=[.!?]) )", text)
    guarded = "".join(fix(p) if p.strip() and not p.isspace() else p for p in parts)
    return guarded, audit


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run_dir", required=True)
    args = ap.parse_args()
    trace = json.load(open(os.path.join(args.run_dir, "trace.json")))
    status = status_by_pseq(trace)
    all_audit = {}
    for which in ("teacher_report.md", "student_report.md"):
        path = os.path.join(args.run_dir, which)
        if not os.path.exists(path):
            continue
        txt = open(path, encoding="utf-8").read()
        guarded, audit = guard_text(txt, status)
        open(os.path.join(args.run_dir, which.replace(".md", "_guarded.md")), "w", encoding="utf-8").write(guarded)
        all_audit[which] = audit
    json.dump(all_audit, open(os.path.join(args.run_dir, "guard_audit.json"), "w"), indent=2, ensure_ascii=False)
    n = sum(len(a) for a in all_audit.values())
    print(f"[guard] neutralised {n} unproven-authorship claim(s) across {len(all_audit)} report(s) -> *_guarded.md")
    for which, audit in all_audit.items():
        for a in audit:
            print(f"  {which} P{a['pseqs']}: {a['before']}")


if __name__ == "__main__":
    main()
