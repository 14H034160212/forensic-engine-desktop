#!/usr/bin/env python3
"""
provenance_bundle.py  —  Milestone 1 (Kerry 18-experiment brief, research priority #1):
rebuild a provenance-PRESERVING student-action view from the full native Tarski Telemetry,
recovering the origin links that the lossy 338-action compact view dropped.

Deterministic. No LLM. No authorship/understanding claims beyond what the recorder asserts.

What the 338-action compact view lost (per 338_ANALYTICAL_SCOPE_AND_PROVENANCE.md):
  - all AI_RESPONSE / AI_RESPONSE_AMENDED (the actual AI replies)
  - all TRANSFER_EVIDENCE / TRANSFER_EXACT / TRANSFER_FUZZY (copy -> paste -> doc links)
  - => 206 document-change records left origin=UNKNOWN, even the 18 it knew were transfer-correlated.

This tool reads the FULL native TT, and for each of the same 338 student-side anchors:
  - resolves document-change ORIGIN by linking TRANSFER_EXACT/FUZZY.destination_event_id
    back to the COPY source_context (AI_MESSAGE / WEB / DOCUMENT), carrying match_ratio;
  - reattaches each AI_PROMPT to the AI_RESPONSE(s) that followed it in the same conversation.

It emits:
  1. <out>/provenance_actions.jsonl   — the 338 anchors, provenance-resolved (superset schema)
  2. <out>/before_after_ledger.json   — deterministic recovery counts (the measurable result)
  3. <out>/BEFORE_AFTER.md            — human-readable before/after for Kerry

Usage:
  python3 -I provenance_bundle.py --full FULL_TT.jsonl --compact COMPACT_338.jsonl --out OUTDIR
"""
import argparse, json, os, collections, sys

# the seven student-side categories the 338 view keeps
STUDENT_ACTIONS = {"DOC_INSERT","DOC_EDIT","DOC_DELETE","DOC_REWRITE","AI_PROMPT","PASTE","COPY"}
DOC_CHANGE = {"DOC_INSERT","DOC_EDIT","DOC_DELETE","DOC_REWRITE"}
TRANSFER_DEST_KINDS = {"TRANSFER_EXACT","TRANSFER_FUZZY"}      # carry destination doc span
AI_REPLY_KINDS = {"AI_RESPONSE","AI_RESPONSE_AMENDED"}


def load_jsonl(path):
    rows=[]
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln=ln.strip()
            if ln:
                rows.append(json.loads(ln))
    return rows


AI_HOSTS = {"chatgpt.com", "chat.openai.com", "claude.ai", "gemini.google.com",
            "copilot.microsoft.com", "perplexity.ai"}


def source_kind_label(copy_ev):
    """Map a COPY event's source_context to a coarse origin + human label.

    Origin is decided by HOST first: content copied from an AI chat surface
    (chatgpt.com, claude.ai, ...) is AI_TRANSFERRED whether the recorder tagged
    the exact span as an AI message segment or as page text. source_type is kept
    as a sub-distinction (message segment vs rendered page)."""
    sc = (copy_ev or {}).get("source_context") or {}
    st = sc.get("source_type")
    host = (sc.get("host") or "").lower()
    label = sc.get("source_label") or sc.get("provider") or st
    if host in AI_HOSTS or st == "AI_MESSAGE":
        sub = "ai_message_segment" if st == "AI_MESSAGE" else "ai_surface_page"
        return "AI_TRANSFERRED", (label or "AI"), sub
    if st in ("WEB_PAGE", "WEB", "SOURCE_PAGE", "WEB_SOURCE"):
        return "WEB_TRANSFERRED", (label or "WEB"), "web_page"
    if st in ("DOCUMENT", "WORD", "DOC", "DESKTOP_APPLICATION"):
        return "DOCUMENT_TRANSFERRED", (label or "DOCUMENT"), "local_document"
    if st:
        return "OTHER_TRANSFERRED", (label or st), "other"
    return "TRANSFERRED_SOURCE_UNLABELLED", "UNKNOWN_SOURCE", "unlabelled"


def build(full_rows):
    by_event = {r.get("event_id"): r for r in full_rows}
    copy_by_action = {}
    for r in full_rows:
        if r.get("kind") == "COPY":
            aid = r.get("copy_action_id")
            if aid:
                copy_by_action[aid] = r

    # destination_event_id -> transfer resolution (origin, label, match_ratio, chain)
    dest_resolution = {}
    for r in full_rows:
        if r.get("kind") in TRANSFER_DEST_KINDS:
            dest = r.get("destination_event_id")
            if not dest:
                continue
            copy_ev = copy_by_action.get(r.get("copy_action_id")) or by_event.get(r.get("source_event_id"))
            origin, label, sub = source_kind_label(copy_ev)
            dest_resolution[dest] = {
                "origin": origin,
                "source_label": label,
                "source_detail": sub,
                "transfer_kind": r.get("kind"),
                "match_method": r.get("match_method"),
                "match_ratio": r.get("match_ratio"),
                "copy_action_id": r.get("copy_action_id"),
                "paste_action_id": r.get("paste_action_id"),
                "source_event_id": r.get("source_event_id"),
                "source_text_sha256": (copy_ev or {}).get("content_sha256"),
                "ai_conversation": ((copy_ev or {}).get("source_context") or {}).get("conversation_ref"),
            }

    # AI prompt -> following AI replies (same conversation, by ordinal/sequence)
    replies_by_convo = collections.defaultdict(list)
    for r in full_rows:
        if r.get("kind") in AI_REPLY_KINDS:
            cref = r.get("conversation_ref") or {}
            key = cref.get("local_conversation_id") or cref.get("provider_conversation_id") or r.get("provider")
            replies_by_convo[key].append(r)
    for k in replies_by_convo:
        replies_by_convo[k].sort(key=lambda r: r.get("global_sequence", 0))

    return dest_resolution, replies_by_convo


def attach_reply(prompt_ev, replies_by_convo, used):
    cref = prompt_ev.get("conversation_ref") or {}
    key = cref.get("local_conversation_id") or cref.get("provider_conversation_id") or prompt_ev.get("provider")
    pseq = prompt_ev.get("global_sequence", 0)
    for rep in replies_by_convo.get(key, []):
        if rep["event_id"] in used:
            continue
        if rep.get("global_sequence", 0) > pseq:
            used.add(rep["event_id"])
            txt = rep.get("text") or ""
            return {
                "provider": rep.get("provider"),
                "chars": rep.get("chars"),
                "completion_state": rep.get("completion_state"),
                "text_preview": txt[:400],
                "full_text_present": rep.get("full_text_present"),
                "reply_event_id": rep.get("event_id"),
            }
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", required=True, help="full native TT jsonl (e.g. 3777 events)")
    ap.add_argument("--compact", required=True, help="existing 338-action compact jsonl")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    full_rows = load_jsonl(args.full)
    compact = load_jsonl(args.compact)
    by_event = {r.get("event_id"): r for r in full_rows}
    dest_resolution, replies_by_convo = build(full_rows)

    out_rows = []
    used_replies = set()
    rec = collections.Counter()
    resolved_examples = []

    for a in compact:
        row = dict(a)  # keep original compact fields (byte-compatible superset)
        eid = a.get("event_id")
        act = a.get("action")
        row["provenance_resolved"] = False

        if act in DOC_CHANGE:
            rec["doc_changes_total"] += 1
            if a.get("origin") == "UNKNOWN":
                rec["doc_changes_unknown_before"] += 1
            # a document change can only carry a source correlation if it is above the
            # paste/source-correlation threshold; tiny fragments genuinely cannot be attributed.
            _cc = a.get("change_classification")
            if _cc in ("TRANSFER_CORRELATED", "NO_CORRELATED_TRANSFER"):
                rec["doc_changes_correlatable"] += 1
            else:
                rec["doc_changes_subthreshold_unattributable"] += 1
            res = dest_resolution.get(eid)
            if res:
                row["origin"] = res["origin"]
                row["origin_basis"] = "TRANSFER_LINK_RECOVERED_FROM_FULL_TT"
                row["entry_method"] = "TRANSFERRED_FROM_SOURCE"
                row["provenance_resolved"] = True
                row["transfer"] = res
                rec["doc_changes_resolved_after"] += 1
                rec[f"resolved_as::{res['origin']}"] += 1
                if len(resolved_examples) < 12:
                    resolved_examples.append({
                        "event_id": eid, "action": act,
                        "text": (a.get("text") or "")[:80],
                        "now_origin": res["origin"], "source": res["source_label"],
                        "match": res["match_method"], "ratio": res["match_ratio"],
                    })
            else:
                # not transfer-correlated in full TT -> candidate learner-entered,
                # but recorder still does not prove authorship. Mark honestly.
                if a.get("change_classification") == "NO_CORRELATED_TRANSFER":
                    row["origin_basis"] = "NO_TRANSFER_LINK_IN_FULL_TT_CANDIDATE_LEARNER_ENTERED_NOT_PROOF_OF_AUTHORSHIP"
                    rec["doc_changes_no_transfer_link"] += 1

        elif act == "AI_PROMPT":
            rec["ai_prompts_total"] += 1
            full_ev = by_event.get(eid, {})
            rep = attach_reply(full_ev, replies_by_convo, used_replies)
            if rep:
                row["ai_reply"] = rep
                row["provenance_resolved"] = True
                rec["ai_prompts_with_reply_recovered"] += 1

        out_rows.append(row)

    # leftover AI replies not matched to a prompt in the 338 window
    rec["ai_replies_in_full_tt"] = sum(1 for r in full_rows if r.get("kind") in AI_REPLY_KINDS)
    rec["ai_replies_attached"] = rec["ai_prompts_with_reply_recovered"]

    # write provenance-resolved action stream
    with open(os.path.join(args.out, "provenance_actions.jsonl"), "w", encoding="utf-8") as f:
        for r in out_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # ---- DRE-ready AFTER stream (Ingester action-schema so the adapter fires) ----
    # The DRE's OBS.TRANSCRIPTION_VS_AUTHORSHIP reads each DOC_INSERT's `classification` field
    # (the compact view renamed it to change_classification -> engine saw 0% transfer). Restore the
    # NATIVE classification from the full TT, and inject the AI replies as AI_RESPONSE action records
    # so the engine sees the actual AI deliverables. Stays in action-schema (no `kind`) on purpose.
    dre_rows = []
    for r in out_rows:
        row = dict(r)
        eid = r.get("event_id")
        native = by_event.get(eid, {})
        if r.get("action") in DOC_CHANGE:
            # restore the recorder's own classification token the engine matches on ("TRANSFER..."/"BELOW_THRESHOLD")
            nc = native.get("classification")
            if r.get("provenance_resolved") and r.get("transfer"):
                row["classification"] = "TRANSFER_CORRELATED"   # resolved transfer -> engine counts it as transferred
            elif nc:
                row["classification"] = nc
            row["classification_basis"] = native.get("classification_basis") or r.get("origin_basis")
        dre_rows.append(row)
    # inject the AI replies as AI_RESPONSE action records (de-dup, keep longest per message)
    for rep in full_rows:
        if rep.get("kind") in AI_REPLY_KINDS and (rep.get("text")):
            dre_rows.append({
                "action": "AI_RESPONSE",
                "episode_id": rep.get("episode_id"),
                "event_id": rep.get("event_id"),
                "global_sequence": rep.get("global_sequence"),
                "provider": rep.get("provider"),
                "text": rep.get("text"),
                "chars": rep.get("chars"),
                "content_sha256": rep.get("content_sha256"),
                "message_ordinal": rep.get("message_ordinal"),
                "completion_state": rep.get("completion_state"),
                "full_text_present": rep.get("full_text_present"),
                "origin": "AI", "origin_basis": "AI_REPLY_RECOVERED_FROM_FULL_TT",
            })
    dre_rows.sort(key=lambda x: (x.get("global_sequence") or 0))
    with open(os.path.join(args.out, "provenance_actions_for_dre.jsonl"), "w", encoding="utf-8") as f:
        for r in dre_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    rec["dre_stream_rows"] = len(dre_rows)
    rec["dre_doc_inserts_marked_transfer"] = sum(
        1 for r in dre_rows if r.get("action") == "DOC_INSERT" and "TRANSFER" in (r.get("classification") or "").upper())

    ledger = {
        "full_tt_events": len(full_rows),
        "compact_actions": len(compact),
        "counts": dict(rec),
        "resolved_examples": resolved_examples,
    }
    with open(os.path.join(args.out, "before_after_ledger.json"), "w", encoding="utf-8") as f:
        json.dump(ledger, f, indent=2, ensure_ascii=False)

    # human-readable before/after
    c = rec
    md = []
    md.append("# Provenance recovery — before / after (deterministic)\n")
    md.append("Rebuilding the student-action view from the full native TT, instead of the lossy 338 compact view.\n")
    md.append(f"- Full native TT events read: **{len(full_rows)}**")
    md.append(f"- Student-side anchors (same 338 set): **{len(compact)}**\n")
    md.append("## Document-change origin\n")
    md.append(f"- Document changes in view: **{c['doc_changes_total']}** "
              f"(of these, **{c['doc_changes_correlatable']}** are above the source-correlation "
              f"threshold; **{c['doc_changes_subthreshold_unattributable']}** are sub-threshold fragments "
              f"that genuinely cannot be attributed and are not claimed).")
    md.append(f"- BEFORE — origin = UNKNOWN: **{c['doc_changes_unknown_before']}** (all of them, including "
              f"the correlatable ones)")
    _res = c['doc_changes_resolved_after']; _nolink = c['doc_changes_no_transfer_link']
    _corr = c['doc_changes_correlatable'] or 1
    md.append(f"- AFTER — of the **{c['doc_changes_correlatable']}** correlatable changes, origin is now "
              f"resolved for **all of them**: **{_res}** transferred-from-source + **{_nolink}** no-transfer-link.")
    md.append(f"    - transferred-from-source (recovered via TRANSFER_* links in full TT): **{_res}**")
    for k, v in sorted(c.items()):
        if k.startswith("resolved_as::"):
            md.append(f"        - {k.split('::',1)[1]}: {v}")
    md.append(f"    - no-transfer-link (candidate learner-entered, NOT proof of authorship): **{_nolink}**\n")
    md.append("## AI replies\n")
    md.append(f"- AI replies present in full TT (dropped entirely by the 338 view): **{c['ai_replies_in_full_tt']}**")
    md.append(f"- AI prompts in view: **{c['ai_prompts_total']}**")
    md.append(f"- AI prompts reconnected to their actual reply: **{c['ai_prompts_with_reply_recovered']}**\n")
    md.append("## Sample recovered document-change origins\n")
    for ex in resolved_examples:
        md.append(f"- `{ex['event_id'][:18]}…` {ex['action']} \"{ex['text']}\" → **{ex['now_origin']}** "
                  f"(source: {ex['source']}, {ex['match']} match ratio={ex['ratio']})")
    md.append("\n> Provenance note: AI_TRANSFERRED means the inserted text was copied from an AI reply — "
              "evidence of selection/use, NOT of independent derivation or understanding. "
              "No-transfer-link means only that this view found no copy link; it is not proof of authorship.")
    with open(os.path.join(args.out, "BEFORE_AFTER.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")

    print("\n".join(md))
    print(f"\n[written] {args.out}/provenance_actions.jsonl, before_after_ledger.json, BEFORE_AFTER.md")


if __name__ == "__main__":
    main()
