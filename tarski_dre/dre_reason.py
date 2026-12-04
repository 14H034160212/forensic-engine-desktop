"""
Tarski DRE — reasoning + reporting layer (Passes 1-7).
Walks the canonical domains, assigns a coverage state to every construct (coarse-to-fine),
evaluates the constructs genuinely in play, then synthesises a small, significant teacher/student
report. Honours the taxonomy contract: controlled-vocabulary identifiers are authoritative;
no forced score; missing evidence preserves uncertainty; copy != understanding, exposure !=
comprehension; every finding is stamped with construct_id + taxonomy_version + taxonomy SHA-256.
LLM backend = Ollama (configurable). Internal reasoning is preserved in full; the report is selective.
"""
import json, os, re, time, urllib.request
from collections import Counter

OLLAMA = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
MODEL = os.environ.get("DRE_MODEL", "mistral-small:latest")

def _chat(system, user, temperature=0.2, num_predict=4096):
    body = {"model": MODEL, "stream": False,
            "options": {"temperature": temperature, "num_ctx": 16384, "num_predict": num_predict},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if any(f in MODEL.lower() for f in ("gpt-oss", "qwq", "deepseek-r1", "qwen3", "magistral", "bonsai")):
        body["think"] = False   # keep reasoning out of the JSON body for reasoning-native models
        # (bonsai = Ternary Bonsai 27B, a Qwen3.x-based thinking model: without this its <think> tokens eat
        #  the num_predict budget and the JSON/markdown body never arrives — staged mode then sees nothing.)
    data = json.dumps(body).encode()
    for attempt in range(3):
        try:
            req = urllib.request.Request(OLLAMA + "/api/chat", data=data,
                                         headers={"Content-Type": "application/json"})
            r = json.load(urllib.request.urlopen(req, timeout=600))
            c = (r.get("message") or {}).get("content", "")
            if c.strip():
                return c
        except Exception:
            pass
        time.sleep(2 * (attempt + 1))
    return ""

def _json(txt):
    m = re.search(r"\{.*\}", txt or "", re.S)
    if not m: return None
    try: return json.loads(m.group(0))
    except Exception:
        s = m.group(0)
        # light salvage: strip trailing commas
        s = re.sub(r",\s*([}\]])", r"\1", s)
        try: return json.loads(s)
        except Exception: return None

def evidence_brief(ep, obs):
    proms = next((o for o in obs if o["observation_id"] == "OBS.PROMPTS"), {})
    all_prompts = proms.get("prompt_texts", [])
    # Include EVERY learner prompt, not just the first 25: a later turn must not be excluded merely for
    # occurring late. Share a character budget across all prompts so a long session shrinks per-prompt text
    # instead of dropping the tail. Tunable via DRE_PROMPT_BRIEF_CHARS.
    _budget = int(os.environ.get("DRE_PROMPT_BRIEF_CHARS", "16000"))
    _per = max(160, _budget // max(1, len(all_prompts)))
    ptexts = "\n".join(f"  P{p['seq']}: {p['text'][:_per]}" for p in all_prompts)
    lines = ["ANALYTICAL OBSERVATIONS (deterministic, evidence-graded):"]
    for o in obs:
        lines.append(f"- [{o['evidence_grade']}] {o['observation_id']}: {o['text']}")
    brief = "\n".join(lines)
    base = (ep.get("baseline_text", "") or "")[:1500]
    fin = (ep.get("artifact_text", "") or "")[:3000]
    # P0-C provenance warning on the final artifact: how much of it was copied/transferred from the AI. A
    # transferred passage is NOT, on its own, evidence of the learner's authorship or understanding.
    _tva = next((o for o in obs if o.get("observation_id") == "OBS.TRANSCRIPTION_VS_AUTHORSHIP"), {})
    _tf = _tva.get("transfer_fraction")
    _fin_note = ("" if _tf is None else
                 f" — PROVENANCE: ~{_tf:.0%} of inserted characters were copy-pasted/transferred from the AI, "
                 "so passages here are NOT by themselves evidence of the learner's authorship or understanding; "
                 "credit conceptual mastery only with separate evidence the learner understood it")
    return (f"EPISODE: {ep['episode_name']} · learner {ep['author_label']} · provider(s) {ep['providers']}\n\n"
            f"{brief}\n\n"
            f"LEARNER PROMPTS (verbatim):\n{ptexts}\n\n"
            f"PRE-EXISTING DOCUMENT (baseline, before the session):\n{base}\n\n"
            f"FINAL DOCUMENT (the document's end state{_fin_note}):\n{fin}\n\n"
            f"CAPTURE LIMITATION: {ep['capture_gaps']['note']}")

SYS = (
 "You are the Tarski Deep Reasoning Engine, reasoning over verifiable learning telemetry against a "
 "canonical taxonomy of learning capabilities. Follow this contract exactly:\n"
 "- Reason broadly; the taxonomy is your search landscape, not a checklist. Most constructs will have "
 "NO meaningful opportunity in a single naturalistic episode — that is a valid, expected result, never a weakness.\n"
 "- Use ONLY these coverage identifiers: COV.RELEVANT_FOUND, COV.RELEVANT_INSUFFICIENT, COV.NO_OPPORTUNITY, "
 "COV.NOT_RELEVANT, COV.NO_MATERIAL_FINDING. Judgement (only when COV.RELEVANT_FOUND): JDG.CONCERN, JDG.MIXED, "
 "JDG.SUPPORTIVE, JDG.STRONG.\n"
 "- Evidence discipline: copy != understanding; exposure != comprehension; temporal sequence != causation; "
 "AI assistance != AI substitution. Missing/incomplete evidence stays uncertain — never convert a capture gap "
 "into certainty in either direction. Each observation has ONE primary construct home; do not double-count it.\n"
 "- PROVENANCE GATE (critical): when the evidence for a construct is a document passage or the final artifact, "
 "check OBS.TRANSCRIPTION_VS_AUTHORSHIP and any COPY/PASTE/TRANSFER signal first. Do NOT award JDG.STRONG or "
 "'high' confidence for conceptual mastery, schema formation or understanding on the basis of a passage that "
 "was copied or transferred from the AI. A transferred artifact can show engagement or selection, but "
 "independent mastery needs SEPARATE evidence the learner understood it (re-expression in their own words, a "
 "correction, a probing question, or a decision going beyond the copied content). A high transfer fraction is a "
 "strong confound that caps the judgement — name it in 'confounds'.\n"
 "- No forced score. Judge only where evidence is genuinely adequate. Give a one-line basis for EVERY coverage state.\n"
 "- SELECTIVITY: in a single naturalistic episode, EXPECT the majority of constructs to be "
 "COV.NO_OPPORTUNITY or COV.NOT_RELEVANT. Only use COV.RELEVANT_FOUND when concrete provenance evidence "
 "(a specific prompt, insert, transfer or artifact passage) actually demonstrates the construct; use "
 "COV.RELEVANT_INSUFFICIENT when it is touched but too thin to judge. Do not mark a construct in play "
 "merely because it is plausible.\n"
 "Output STRICT JSON only.")

def reason_domain(dom, constructs, brief):
    clist = "\n".join(f"  {c['id']} — {c['name']} (era {c['era']}): {c['guidepost']}" for c in constructs)
    user = (f"DOMAIN {dom['id']} — {dom['name']}\nCore question: {dom['question']}\n\n"
            f"CONSTRUCTS (assign a coverage state to EACH):\n{clist}\n\n"
            f"EVIDENCE:\n{brief}\n\n"
            "Return STRICT JSON:\n"
            '{"domain_relevance":"<=1 line: is this domain in play here, and why>",'
            '"constructs":[{"id":"'+dom['id']+'.XXX","coverage":"COV.*","basis":"<=1 line",'
            '"judgement":"JDG.* or null (only if COV.RELEVANT_FOUND)","confidence":"low|moderate|high or null",'
            '"evidence":"which observations/prompt-refs support this","confounds":"alternatives / capture limits or null"}]}')
    out = _chat(SYS, user)
    j = _json(out)
    if not j:
        return {"domain_relevance": "(parse failed)", "constructs": [], "_raw": out[:400]}
    # P1-B deterministic consistency: ONLY COV.RELEVANT_FOUND may carry a judgement/confidence. The model
    # sometimes attaches a JDG to an INSUFFICIENT / NO_OPPORTUNITY / NOT_RELEVANT construct; void it here so
    # downstream findings and the report can never read a judgement off missing/thin evidence.
    for c in j.get("constructs", []):
        if c.get("coverage") != "COV.RELEVANT_FOUND":
            if c.get("judgement") not in (None, "null", ""):
                c["judgement_voided"] = c.get("judgement")  # audit trail of what was removed
            c["judgement"] = None
            c["confidence"] = None
    return j

def synthesise(tax, ep, findings_in_play, brief):
    fl = "\n".join(f"- {f['id']} [{f.get('coverage')}/{f.get('judgement')}] {f.get('basis','')} "
                   f"(evidence: {f.get('evidence','')})" for f in findings_in_play[:40])
    user = (f"You have completed a broad coverage walk of the taxonomy for this episode. The constructs "
            f"genuinely in play, with episode judgements, are:\n{fl}\n\nEVIDENCE CONTEXT:\n{brief}\n\n"
            "Now write the SELECTIVE teacher-facing report. Report only what a thoughtful teacher most "
            "needs to notice — usually 3-6 findings ranked by educational significance, in plain language. "
            "Developmental change may outrank absolute level; avoid turning every mixed signal into a warning; "
            "do not list the dark taxonomy.\n"
            "GROUNDING RULE (strict): only COV.RELEVANT_FOUND constructs (which carry a JDG judgement above) "
            "may be reported as a demonstrated capability or as 'strength_to_leverage'. COV.RELEVANT_INSUFFICIENT "
            "constructs were touched but are too thin to judge — mention them only as 'insufficient evidence to "
            "assess', never as a strength and never with 'high' confidence. Do NOT upgrade an insufficient or "
            "no-opportunity construct into a strength; 'strength_to_leverage' must be a COV.RELEVANT_FOUND "
            "construct or null. A statement of absence (e.g. 'no AI use') requires actual observations, not "
            "missing telemetry. Return STRICT JSON:\n"
            '{"headline":"<=1 sentence overall impression of THIS episode (not the learner as a person)",'
            '"findings":[{"finding":"plain-language, cite the construct in brackets e.g. [D10.COGNITIVE_LOAD_OFFLOADING]",'
            '"significance":"why a teacher should care now","evidence":"the provenance basis","confidence":"low|moderate|high"}],'
            '"strength_to_leverage":"a demonstrated capability to build on, or null",'
            '"next_learning_opportunity":"the smallest useful next task/prompt/condition",'
            '"how_the_learner_used_ai":"1-2 plain sentences",'
            '"important_uncertainty":"what the capture gaps or thin evidence prevent us from claiming"}')
    return _json(_chat(SYS, user, num_predict=3000)) or {"headline": "(synthesis parse failed)"}

def synthesise_student(ep, teacher_report, brief):
    tf = json.dumps(teacher_report)[:2500]
    user = (f"Here is the internal teacher analysis of {ep['author_label']}'s learning session:\n{tf}\n\n"
            "Rewrite it as a short, warm, encouraging note TO THE LEARNER (second person, plain language, "
            "no jargon, no construct codes). Be specific and honest, affirm what they genuinely did well, "
            "and give ONE concrete next step. Keep it to a few short paragraphs. Return STRICT JSON:\n"
            '{"note":"the full learner-facing note as a few short paragraphs",'
            '"you_did_well":["2-4 short plain bullets"],"one_next_step":"one concrete thing to try next"}')
    return _json(_chat(SYS, user, num_predict=1800)) or {"note": "(student synthesis parse failed)"}

def run(tax, ep, obs, outdir, progress=None):
    """progress(stage, done, total, note) — optional callback so a UI can show live progress.
    stage is 'domain' during the coverage walk, then 'synthesise'/'student'/'done'."""
    def _p(stage, done, total, note=""):
        if progress:
            try: progress(stage, done, total, note)
            except Exception: pass
    os.makedirs(outdir, exist_ok=True)
    # P0 admission gate (deterministic, before any LLM work): refuse to produce a learning assessment when
    # the input carries no recognised Tarski Telemetry events. Prevents fabricating "no activity / no AI use"
    # claims from an unparsable or wrong-schema file (e.g. syntactically valid JSONL that is not native TT).
    _KNOWN_KINDS = {"SESSION_START", "DOCUMENT_BASELINE", "DOCUMENT_FINAL_TEXT", "AI_PROMPT", "AI_RESPONSE",
                    "AI_RESPONSE_AMENDED", "AI_MESSAGE_OBSERVED", "AI_RESPONSE_STARTED", "DOC_INSERT",
                    "DOC_EDIT", "DOC_DELETE", "DOC_REWRITE", "DOC_WHITESPACE_CHANGE", "COPY", "PASTE",
                    "TRANSFER_EVIDENCE", "TRANSFER_EXACT", "TRANSFER_NEAR", "SOURCE_SEGMENT_EXPOSURE",
                    "EXPOSURE_SUMMARY", "CAPTURE_LIMITATION", "CONNECTOR_GAP_START"}
    _recognised = sum(c for k, c in ep.get("kinds", {}).items() if k in _KNOWN_KINDS)
    if _recognised == 0:
        raise ValueError(
            "UNSUPPORTED_SCHEMA / ZERO_EVENTS: no recognised Tarski Telemetry events in the input "
            f"({ep.get('n_events', 0)} records parsed, 0 with a known TT event kind). Refusing to generate a "
            "teacher/student assessment: a learning judgement requires actual recorded activity, and an absence "
            "claim requires real observations, not missing/unreadable telemetry. Check the file is a native "
            "Tarski Telemetry provenance log.")
    brief = evidence_brief(ep, obs)
    # Evidence selection: on a large Episode the single global brief truncates most of the learner's
    # text. When enabled, build a focused, budgeted brief PER DOMAIN instead (keeps the learner's own
    # text, ranks the rest by relevance to that domain). Default off for backward compatibility.
    use_select = os.environ.get("DRE_EVIDENCE_SELECT", "0").strip().lower() not in ("0", "false", "no", "")
    _select = None
    if use_select:
        try:
            import evidence_select as _select
            print("  [evidence selection: per-domain, budgeted]", flush=True)
        except Exception as e:
            print(f"  [evidence_select unavailable ({e}) → single global brief]", flush=True)
            _select = None
    stamp = {"construct id stamped per finding": True, "taxonomy_version": tax["version"],
             "taxonomy_sha256": tax["sha256"]}
    # Pass 1-3: coverage traversal + evaluation, domain by domain (coarse-to-fine)
    domain_results = {}
    all_constructs_by_dom = {}
    for c in tax["constructs"].values():
        all_constructs_by_dom.setdefault(c["domain"], []).append(c)
    findings_in_play = []
    evidence_manifest = {}   # per-domain: which event seqs actually reached the reasoner (selection audit)
    CHUNK = 12   # cap constructs per LLM call so the JSON reply is never truncated (fixes large domains like D06)
    # Decision backend for the coverage classification step: 'local' (LLM, default) or 'jev' (TypeSafe
    # System One typed decisions). Report SYNTHESIS always stays local — Jev does not generate text.
    backend = os.environ.get("DRE_DECISION_BACKEND", "local").strip().lower()
    classify = reason_domain
    if backend in ("local_typed", "typed"):
        try:
            import typed_local
            classify = typed_local.classify_domain
            print("  [decision backend: LOCAL constrained typed decoding]", flush=True)
        except Exception as e:
            print(f"  [local_typed backend unavailable ({e}) → freeform local]", flush=True)
    elif backend == "jev":
        try:
            import jev_backend
            if jev_backend.available():
                classify = jev_backend.classify_domain
                print("  [decision backend: JEV typed decisions]", flush=True)
            else:
                print("  [DRE_DECISION_BACKEND=jev but TYPESAFE_API_KEY missing → falling back to local]", flush=True)
        except Exception as e:
            print(f"  [jev backend unavailable ({e}) → local]", flush=True)
    dom_ids = sorted(tax["domains"])
    ndoms = len(dom_ids)
    for di, did in enumerate(dom_ids):
        dom = tax["domains"][did]
        cons = all_constructs_by_dom.get(did, [])
        _p("domain", di, ndoms, f"{did} — {dom['name']}")
        dom_brief = brief
        if _select is not None:
            try:
                dom_brief, _seqs = _select.brief_for_domain(ep, obs, dom, cons)
                evidence_manifest[did] = _seqs
            except Exception:
                dom_brief = brief
        merged = {"domain_relevance": "", "constructs": []}
        for i in range(0, len(cons), CHUNK):
            part = classify(dom, cons[i:i+CHUNK], dom_brief)
            if part.get("domain_relevance") and not merged["domain_relevance"]:
                merged["domain_relevance"] = part["domain_relevance"]
            merged["constructs"].extend(part.get("constructs", []))
        res = merged
        # stamp every construct finding
        for cf in res.get("constructs", []):
            cf["construct_id"] = cf.get("id")
            cf["taxonomy_version"] = tax["version"]
            cf["taxonomy_sha256"] = tax["sha256"]
            if cf.get("coverage") in ("COV.RELEVANT_FOUND", "COV.RELEVANT_INSUFFICIENT"):
                findings_in_play.append(cf)
        domain_results[did] = res
        in_play_n = sum(1 for c in res.get('constructs',[]) if c.get('coverage') in ('COV.RELEVANT_FOUND','COV.RELEVANT_INSUFFICIENT'))
        print(f"  {did} {dom['name'][:34]:34} — in play: {in_play_n}/{len(res.get('constructs',[]))}", flush=True)
        _p("domain", di + 1, ndoms, f"{did} in play {in_play_n}/{len(res.get('constructs',[]))}")
        # Checkpoint: persist completed-domain results after every domain, before the final writing stage,
        # so a late error never loses the reasoning already done. Atomic (tmp + replace); never fatal.
        try:
            _ckpt = {"stage": "coverage_walk", "domains_done": list(domain_results.keys()),
                     "taxonomy": {"version": tax["version"], "sha256": tax["sha256"]},
                     "coverage_walk": domain_results, "constructs_in_play": findings_in_play}
            _tmp = os.path.join(outdir, "checkpoint.json.tmp")
            json.dump(_ckpt, open(_tmp, "w", encoding="utf-8"), indent=2)
            os.replace(_tmp, os.path.join(outdir, "checkpoint.json"))
        except Exception:
            pass
    # Pass 6-7: significance synthesis + teacher report + student report
    _p("synthesise", ndoms, ndoms, "Writing the teacher report")
    report = synthesise(tax, ep, findings_in_play, brief)
    _p("student", ndoms, ndoms, "Writing the student reflection")
    student = synthesise_student(ep, report, brief)

    internal = {"episode": {k: ep[k] for k in ("episode_id","episode_name","author_label","recorder_version",
                                               "started_at","ended_at","providers","capture_gaps")},
                "taxonomy": {"version": tax["version"], "sha256": tax["sha256"]},
                "observations": obs, "coverage_walk": domain_results,
                "constructs_in_play": findings_in_play,
                "evidence_manifest": evidence_manifest,
                "integrity": ep.get("integrity", {})}
    json.dump(internal, open(os.path.join(outdir, "internal_consideration.json"), "w", encoding="utf-8"), indent=2)
    json.dump(report, open(os.path.join(outdir, "report.json"), "w", encoding="utf-8"), indent=2)
    json.dump(student, open(os.path.join(outdir, "student.json"), "w", encoding="utf-8"), indent=2)
    _write_report_md(tax, ep, obs, findings_in_play, report, os.path.join(outdir, "teacher_report.md"))
    _write_student_md(tax, ep, student, os.path.join(outdir, "student_report.md"))
    # coverage summary for quick audit
    cov = Counter()
    for d in domain_results.values():
        for c in d.get("constructs", []): cov[c.get("coverage")] += 1
    internal["coverage_summary"] = dict(cov)
    json.dump(internal, open(os.path.join(outdir, "internal_consideration.json"), "w", encoding="utf-8"), indent=2)
    _p("done", ndoms, ndoms, "Reports ready")
    return internal, report

def _write_report_md(tax, ep, obs, in_play, report, path):
    L = []
    L.append(f"# Tarski DRE — Learning Report")
    L.append(f"*Episode: {ep['episode_name']} · learner: {ep['author_label']} · "
             f"taxonomy v{tax['version']} (sha256 {tax['sha256'][:12]}…)*\n")
    L.append(f"**{report.get('headline','')}**\n")
    L.append("## Most important findings")
    for f in report.get("findings", []):
        L.append(f"- **{f.get('finding','')}**  \n  _Why it matters:_ {f.get('significance','')}  "
                 f"_Evidence:_ {f.get('evidence','')} · _confidence:_ {f.get('confidence','')}")
    if report.get("strength_to_leverage"):
        L.append(f"\n**Strength to leverage:** {report['strength_to_leverage']}")
    if report.get("next_learning_opportunity"):
        L.append(f"\n**Next useful learning opportunity:** {report['next_learning_opportunity']}")
    if report.get("how_the_learner_used_ai"):
        L.append(f"\n**How the learner used AI:** {report['how_the_learner_used_ai']}")
    if report.get("important_uncertainty"):
        L.append(f"\n**Important uncertainty:** {report['important_uncertainty']}")
    L.append(f"\n---\n_Coverage walk: {len(tax['constructs'])} constructs across {len(tax['domains'])} "
             f"domains considered; {len(in_play)} in play. Full reasoning and evidence preserved in "
             f"`internal_consideration.json` (drill-down + audit). Reason broadly · Report selectively · "
             f"Preserve everything underneath._")
    open(path, "w", encoding="utf-8").write("\n".join(L))

def _write_student_md(tax, ep, student, path):
    L = [f"# Your learning session — a quick reflection",
         f"*{ep['episode_name']} · generated by the Tarski Deep Reasoning Engine*\n"]
    L.append(student.get("note", ""))
    if student.get("you_did_well"):
        L.append("\n**What you did well**")
        for b in student["you_did_well"]:
            L.append(f"- {b}")
    if student.get("one_next_step"):
        L.append(f"\n**One thing to try next:** {student['one_next_step']}")
    L.append("\n---\n_This reflection is based only on what the session recorded, and some of the AI's "
             "replies weren't fully captured — so treat it as a helpful mirror, not a final verdict._")
    open(path, "w", encoding="utf-8").write("\n".join(L))

# =====================================================================================================
# STAGED REASONING MODE  (opt-in: DRE_MODE=staged)
# -----------------------------------------------------------------------------------------------------
# An alternative to the single-pass coverage-walk run() above. Rationale (Kerry's 18-experiment brief):
# models find the quiet high-value learning events in their reasoning but drop them from the final report,
# and credit AI-copied content as mastery. The staged pipeline keeps candidate events alive and verifies
# each one's provenance BEFORE a final narrative selects from them:
#   1. DISCOVER   — windowed (map-reduce) scan lists candidate learning events (beats primacy bias)
#   2. TRIGGER    — deterministic signature pre-scan forces the quiet events in as candidates
#   3. CONNECT    — proposes relationships across candidates
#   4. VERIFY     — DETERMINISTIC gate: citation must exist; anything resting on AI-transferred text is
#                   downgraded to "selection/use, not authorship" from the recovered provenance
#   5. SYNTHESISE — Teacher+Student reports over ONLY verified candidates + provenance constraints
#   6. GUARD      — deterministic authorship guard neutralises unproven-authorship language in code
# Validated in the research harness (4/6 genuine discrimination vs 0-1/6 single-pass). This reads the
# already-ingested episode (ep['ai_turns'] + ep['doc_inserts']), so it generalises to ANY uploaded episode;
# no episode-specific anchors are used (anchors live only in the eval benchmark, never in the pipeline).
# run() is unchanged and stays the default; staged mode is selected by DRE_MODE=staged at the call site.

_STG_DISCOVER_SYS = (
    "You are an educational forensic analyst. You are given ONE WINDOW of a learner's self-directed "
    "AI-study timeline. Examine EVERY line in this window and list the candidate learning events that could "
    "matter pedagogically. Look specifically for these signatures (report any that appear):\n"
    "  - the learner correcting THEIR OWN earlier statement (self-correction/repair)\n"
    "  - the learner re-explaining a formula or idea in their OWN words (e.g. describing what a function does)\n"
    "  - the learner inventing an ANALOGY or comparison of their own\n"
    "  - the learner REUSING a procedure they did earlier (e.g. 'again', 'as before')\n"
    "  - the learner CHALLENGING or correcting an AI explanation\n"
    "  - the learner stating a LEARNING PREFERENCE or how they think\n"
    "  - text the learner COPIED from the AI (flag as copied — selection/use, NOT the learner's understanding)\n"
    "Be exhaustive for THIS window; do not stop at a few. Cite only learner-action P-numbers (lines 'P<n>'); "
    "lines 'R<n>' are AI replies for context — never cite an R as a learning event. "
    "Output ONLY JSON: {\"candidates\":[{\"pseq\":int,\"type\":str,\"why\":str}]}.")

_STG_CONNECT_SYS = (
    "Given candidate learning events, propose relationships ACROSS events (e.g. a self-correction that is "
    "later reused; an AI-challenge that leads to a stated preference). Output ONLY JSON: "
    "{\"relations\":[{\"pseqs\":[int],\"insight\":str}]}.")

_STG_SYNTH_SYS = (
    "Write a TEACHER report and a STUDENT report. You are given PRIORITY findings and OTHER findings. "
    "You MUST write one specific sentence for EACH priority finding, interpreting its trigger_snippet (say what "
    "the learner actually did — e.g. corrected their own earlier statement, re-explained an idea in their own "
    "words, made an analogy, challenged the AI, reused a procedure, stated a preference), and cite its P-number. "
    "For EACH entry in self_repairs, write one sentence describing it as a cross-turn SELF-CORRECTION: the "
    "learner first stated something (before_pseq) and then corrected their own earlier statement (correction_pseq) "
    "— name both P-numbers and say what changed (this is strong evidence of self-monitoring). "
    "Then summarise the other findings briefly. Rules: cite each finding's P-number. CRITICAL authorship rule: "
    "each finding has an authorship_status. For status 'COPIED_NOT_AUTHORSHIP' or 'UNPROVEN' you must NOT use "
    "the words independently, derived, mastered, constructed, or 'on their own' — describe only the observable "
    "action (asked a question, introduced text, summarised, copied from the AI) and, where useful, suggest an "
    "independent check to test real understanding. Reserve authorship/mastery language for status "
    "'LEARNER_AUTHORED' only. Be specific about the actual events. "
    "Output markdown with a '## TEACHER' section then a '## STUDENT' section.")


def _stg_stream_rows(ep):
    """Build the provenance-bearing action stream the staged pipeline reasons over, straight from the
    already-ingested episode — learner prompts + AI replies from ep['ai_turns'], document inserts (with their
    transfer classification as the authorship/provenance signal) from ep['doc_inserts']. In-engine, all seqs
    share one global_sequence space, so P-citations are unambiguous."""
    rows = []
    for t in ep.get("ai_turns", []):
        if t.get("role") == "prompt":
            rows.append({"action": "AI_PROMPT", "global_sequence": t.get("seq"),
                         "text": t.get("text") or "", "origin": "learner"})
        elif t.get("role") == "response":
            rows.append({"action": "AI_RESPONSE", "global_sequence": t.get("seq"),
                         "text": t.get("text") or "", "origin": "ai"})
    for i in ep.get("doc_inserts", []):
        cls = (i.get("classification") or "").upper()
        row = {"action": "DOC_INSERT", "global_sequence": i.get("seq"),
               "text": i.get("text") or "", "origin": "document"}
        if cls.startswith("TRANSFER"):   # consistent with OBS.TRANSCRIPTION_VS_AUTHORSHIP (dre_core)
            row["provenance_resolved"] = True
            row["transfer"] = {"origin": "AI_TRANSFERRED",
                               "source_label": "an AI/source (copy-paste transfer)"}
        rows.append(row)
    rows.sort(key=lambda r: r.get("global_sequence") or 0)
    return rows


def _stg_build_digest(rows):
    """One compact line per meaningful action: P<seq> | KIND | origin[ COPIED tag] | text. Learner prompts get
    a large char budget (the subtle signal — self-correction / analogy / own-words — often sits past char 300);
    copied/inserted content stays short. AI replies are R<i> so they are never cited as learning events."""
    PROMPT_CAP = int(os.environ.get("STAGED_PROMPT_CAP", "1200"))
    OTHER_CAP = 180
    lines, origin_by_pseq, reply_i = [], {}, 0
    for r in rows:
        act = r.get("action")
        ps = r.get("global_sequence")
        txt = (r.get("text") or "").replace("\n", " ").strip()
        if not txt and act != "DOC_INSERT":
            continue
        og = r.get("origin") or ""
        tr = r.get("transfer", {})
        if act == "AI_RESPONSE":
            reply_i += 1
            if txt:
                lines.append(f"R{reply_i} | AI_REPLY | ai | {txt[:OTHER_CAP]}")
            continue
        tag = ""
        if act == "DOC_INSERT" and r.get("provenance_resolved") and tr:
            tag = f" [COPIED FROM {tr.get('source_label', '?')} — selection/use, NOT authorship]"
            origin_by_pseq[ps] = "AI_TRANSFERRED" if tr.get("origin") == "AI_TRANSFERRED" else tr.get("origin")
        if act in ("AI_PROMPT", "DOC_INSERT", "COPY") and txt:
            cap = PROMPT_CAP if act == "AI_PROMPT" else OTHER_CAP
            lines.append(f"P{ps} | {act} | {og}{tag} | {txt[:cap]}")
    return "\n".join(lines), origin_by_pseq


def staged_run(tax, ep, obs, outdir, progress=None):
    """Staged discover->trigger->connect->verify->synthesise->guard reasoning. Same signature and output
    contract as run(): returns (internal, report) and writes teacher_report.md, student_report.md,
    report.json, student.json, internal_consideration.json so the API/UI consume it identically."""
    import trigger_pack
    import authorship_guard as ag

    def _p(stage, done, total, note=""):
        if progress:
            try: progress(stage, done, total, note)
            except Exception: pass

    os.makedirs(outdir, exist_ok=True)
    # Same P0 admission gate as run(): refuse to assess an input with no recognised Tarski Telemetry events.
    _KNOWN = {"SESSION_START", "DOCUMENT_BASELINE", "DOCUMENT_FINAL_TEXT", "AI_PROMPT", "AI_RESPONSE",
              "AI_RESPONSE_AMENDED", "AI_MESSAGE_OBSERVED", "AI_RESPONSE_STARTED", "DOC_INSERT", "DOC_EDIT",
              "DOC_DELETE", "DOC_REWRITE", "DOC_WHITESPACE_CHANGE", "COPY", "PASTE", "TRANSFER_EVIDENCE",
              "TRANSFER_EXACT", "TRANSFER_NEAR", "SOURCE_SEGMENT_EXPOSURE", "EXPOSURE_SUMMARY",
              "CAPTURE_LIMITATION", "CONNECTOR_GAP_START"}
    if sum(c for k, c in ep.get("kinds", {}).items() if k in _KNOWN) == 0:
        raise ValueError("UNSUPPORTED_SCHEMA / ZERO_EVENTS: no recognised Tarski Telemetry events in the input.")

    rows = _stg_stream_rows(ep)
    stream_path = os.path.join(outdir, "_staged_stream.jsonl")
    with open(stream_path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    digest, origin_by_pseq = _stg_build_digest(rows)
    valid_pseq = {r.get("global_sequence") for r in rows if r.get("global_sequence") is not None}
    trace = {"mode": "staged", "model": MODEL, "digest_lines": digest.count("\n") + 1}

    # 1. DISCOVER — windowed map-reduce (defeats primacy bias: a single pass returns only early events)
    lines = digest.split("\n")
    nwin = max(1, int(os.environ.get("STAGED_WINDOWS", "4")))
    size = (len(lines) + nwin - 1) // nwin
    cands_by_pseq, per_window = {}, []
    for w in range(nwin):
        _p("discover", w, nwin, f"Scanning window {w+1}/{nwin}")
        chunk = "\n".join(lines[w * size:(w + 1) * size])
        if not chunk.strip():
            continue
        d = _json(_chat(_STG_DISCOVER_SYS, f"WINDOW {w+1}/{nwin}:\n" + chunk,
                        temperature=0.0, num_predict=2048)) or {"candidates": []}
        cs = d.get("candidates", []) if isinstance(d, dict) else []
        per_window.append({"window": w + 1, "n": len(cs)})
        for c in cs:
            ps = c.get("pseq")
            if ps is not None and ps not in cands_by_pseq:
                cands_by_pseq[ps] = c

    # 2. TRIGGER — deterministic signature pre-scan + cross-turn self-repair pairing (generic cues, not
    #    answer words): force the quiet high-value events in so the model need only INTERPRET them.
    trig = trigger_pack.scan(stream_path)
    self_repairs = trigger_pack.detect_self_repairs(stream_path)
    n_trig_new = 0
    for c in trig:
        ps = c.get("pseq")
        if ps is None:
            continue
        if ps in cands_by_pseq:
            cands_by_pseq[ps].setdefault("trigger_types", []).append(c["type"])
        else:
            cands_by_pseq[ps] = {"pseq": ps, "type": c["type"], "why": c["why"],
                                 "trigger_snippet": c.get("trigger_snippet"), "from": "trigger_pack"}
            n_trig_new += 1
    cands = list(cands_by_pseq.values())
    trace.update({"discovery_windows": per_window, "trigger_pack_matches": len(trig),
                  "trigger_pack_new_candidates": n_trig_new, "self_repairs": self_repairs,
                  "discovered": cands})

    # 3. CONNECT
    _p("connect", 0, 1, "Connecting events")
    rels = (_json(_chat(_STG_CONNECT_SYS, "CANDIDATES:\n" + json.dumps(cands),
                        temperature=0.0, num_predict=1536)) or {"relations": []}).get("relations", [])
    trace["relations"] = rels

    # 4. VERIFY — deterministic provenance + citation gate
    verified = []
    for cand in cands:
        ps = cand.get("pseq")
        v = dict(cand)
        v["citation_valid"] = ps in valid_pseq
        prov = origin_by_pseq.get(ps)
        if prov:
            v["provenance"] = prov
            v["authorship_status"] = "COPIED_NOT_AUTHORSHIP"
            v["authorship_gate"] = "DOWNGRADED: cited content was copied — selection/use, not authorship"
        else:
            v["provenance"] = "no_transfer_link"
            v["authorship_status"] = "UNPROVEN"
            v["authorship_gate"] = "UNPROVEN: no transfer link, but authorship not established either"
        if v["citation_valid"]:
            verified.append(v)
    trace["verified"] = verified

    # 5. SYNTHESISE — every priority (trigger-detected, quiet, high-value) finding must be written up
    _p("synthesise", 0, 1, "Writing teacher + student reports")
    priority = [v for v in verified if v.get("trigger_snippet") or v.get("trigger_types")]
    other = [v for v in verified if not (v.get("trigger_snippet") or v.get("trigger_types"))]
    synth_input = {"priority_findings": priority, "self_repairs": self_repairs,
                   "other_findings": other, "relations": rels}
    trace["priority_findings"] = [p.get("pseq") for p in priority]
    report_md = _chat(_STG_SYNTH_SYS, "FINDINGS + RELATIONS:\n" + json.dumps(synth_input, indent=1),
                      temperature=0.2, num_predict=2500)
    parts = re.split(r"##\s*STUDENT", report_md, flags=re.I)
    teacher = re.sub(r"##\s*TEACHER", "", parts[0], flags=re.I).strip()
    student = parts[1].strip() if len(parts) > 1 else "(no student section parsed)"
    teacher_md = (f"# Tarski DRE — Learning Report (staged)\n"
                  f"*Episode: {ep.get('episode_name','')} · learner: {ep.get('author_label','')} · "
                  f"taxonomy v{tax.get('version','')} (sha256 {str(tax.get('sha256',''))[:12]}…)*\n\n" + teacher + "\n")
    student_md = (f"# Your learning session — a quick reflection (staged)\n"
                  f"*{ep.get('episode_name','')} · generated by the Tarski Deep Reasoning Engine*\n\n" + student + "\n")
    open(os.path.join(outdir, "teacher_report_raw.md"), "w", encoding="utf-8").write(teacher_md)
    open(os.path.join(outdir, "student_report_raw.md"), "w", encoding="utf-8").write(student_md)

    # 6. GUARD — deterministic authorship guard: enforce provenance language in code, not trust the model
    status = {v.get("pseq"): v.get("authorship_status", "UNPROVEN") for v in verified}
    t_guarded, t_audit = ag.guard_text(teacher_md, status)
    s_guarded, s_audit = ag.guard_text(student_md, status)
    open(os.path.join(outdir, "teacher_report.md"), "w", encoding="utf-8").write(t_guarded)
    open(os.path.join(outdir, "student_report.md"), "w", encoding="utf-8").write(s_guarded)
    trace["guard_neutralised"] = len(t_audit) + len(s_audit)

    # structured outputs so the API/UI consume staged exactly like single-pass
    _conf = {"COPIED_NOT_AUTHORSHIP": "copy — not authorship", "UNPROVEN": "authorship unproven",
             "LEARNER_AUTHORED": "learner-authored"}
    findings = [{"finding": (p.get("why") or p.get("type") or "learning event"),
                 "significance": p.get("authorship_gate", ""),
                 "evidence": f"P{p.get('pseq')}" + (f" · {p.get('trigger_snippet')}" if p.get("trigger_snippet") else ""),
                 "confidence": _conf.get(p.get("authorship_status"), "")} for p in priority]
    report = {"headline": f"Staged reasoning found {len(priority)} high-value learning signal(s) "
                          f"across {len(verified)} verified event(s); authorship provenance-gated.",
              "findings": findings, "mode": "staged"}
    student_obj = {"note": student.strip(), "you_did_well": [], "one_next_step": ""}
    internal = {"mode": "staged", "taxonomy": {"version": tax.get("version"), "sha256": tax.get("sha256")},
                "coverage_summary": {"verified": len(verified), "priority": len(priority)},
                "constructs_in_play": [f"P{p.get('pseq')}" for p in priority],
                "staged_trace": trace, "integrity": ep.get("integrity", {})}
    json.dump(internal, open(os.path.join(outdir, "internal_consideration.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    json.dump(report, open(os.path.join(outdir, "report.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    json.dump(student_obj, open(os.path.join(outdir, "student.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    json.dump(trace, open(os.path.join(outdir, "staged_trace.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    _p("done", nwin, nwin, "Reports ready")
    print(f"[staged] discovered={len(cands)} relations={len(rels)} verified={len(verified)} "
          f"priority={len(priority)} guard_neutralised={trace['guard_neutralised']} -> {outdir}")
    return internal, report


if __name__ == "__main__":
    import dre_core
    RES = os.path.join(os.path.dirname(__file__), "resources")
    tax, ep, obs = dre_core.load_all(
        os.path.join(RES, "sample_episode.jsonl"),
        os.path.join(RES, "demo_taxonomy.md"))
    _mode = os.environ.get("DRE_MODE", "single").strip().lower()
    print(f"DRE reasoning · mode={_mode} · model={MODEL} · taxonomy v{tax['version']} · {len(tax['constructs'])} constructs")
    t0 = time.time()
    _fn = staged_run if _mode == "staged" else run
    internal, report = _fn(tax, ep, obs, os.path.join(os.path.dirname(__file__), "out"))
    print(f"\nDONE in {int(time.time()-t0)}s → out/teacher_report.md + out/internal_consideration.json")
    print("\n===== TEACHER REPORT =====")
    print(open(os.path.join(os.path.dirname(__file__), "out", "teacher_report.md"), encoding="utf-8").read())
    print("\n===== STUDENT REPORT =====")
    print(open(os.path.join(os.path.dirname(__file__), "out", "student_report.md"), encoding="utf-8").read())
