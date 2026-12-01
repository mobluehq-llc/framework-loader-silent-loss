#!/usr/bin/env python3
"""CH stage 0b: is the content a benchmark QUESTION needs lost by default PDF loaders? (PLAN.md AMENDMENT 3.)
Stage 0 measured page loss against gt_text; the registered bar P1 says "content that a benchmark question needs".
This runner closes that gap with OHR-Bench's own question file (qas_v2.json: doc_name, evidence_context, evidence_source,
answers). It imports the FROZEN stage-0 runner (ch_stage0.py, sha256 6b688e22...a8f60) for the loaders and the tokeniser.

Rule (conservative: a token found ANYWHERE in the loader's output for the document counts as kept):
  evidence is LOST for (question, loader) if, over the whole document text the loader returns,
    word recall of the evidence < 0.8 (evidence with >= 5 word tokens), or
    numeric-token recall of the evidence < 1.0 (evidence with >= 1 numeric token),
  AND the same test PASSES on the document's gt_text (so the evidence is measurable at all; else the question is unscorable).
Primary scope: evidence_source in {text, table}; formula, chart and reading-order questions are reported apart.
Image-only files (stage-0 definition, read from the stage-0 rows) are excluded from the bar and reported apart.
Bar P1q: for one or more loaders, >= 5% of text-layer files with a scorable question have at least one question whose
evidence is lost, Clopper-Pearson lower 95% limit > 2%.  Harness bar H0: with gt_text fed in as the "loader", loss <= 2%
of scorable questions (it is 0 by construction unless the tokeniser is broken).
Usage: ch_stage0b.py --data DIR --qa QAS_JSON --rows CH0_ROWS_JSONL --out DIR [--workers 3] [--limit N] | --selftest
PYTHONPATH must include the pinned loader packages (~/bm-dl/ch_pkgs)."""
import argparse, collections, hashlib, json, math, os, signal, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ch_stage0 as S0
from multiprocessing import Pool

PRIMARY = ("text", "table")


def cp(k, n, a=0.05):
    """Clopper-Pearson by bisection, binomial tail in log space (stage 0's cp overflows for n > ~300)."""
    def logpmf(i, p):
        if p <= 0: return 0.0 if i == 0 else -math.inf
        if p >= 1: return 0.0 if i == n else -math.inf
        return math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * math.log(p) + (n - i) * math.log1p(-p)
    def tail(lo_i, hi_i, p): return sum(math.exp(logpmf(i, p)) for i in range(lo_i, hi_i + 1))
    lo, hi = 0.0, 1.0
    if k > 0:
        x, y = 0.0, 1.0
        for _ in range(60):
            m = (x + y) / 2
            if tail(k, n, m) < a / 2: x = m
            else: y = m
        lo = (x + y) / 2
    if k < n:
        x, y = 0.0, 1.0
        for _ in range(60):
            m = (x + y) / 2
            if tail(0, k, m) > a / 2: x = m
            else: y = m
        hi = (x + y) / 2
    return lo, hi


def passes(ev, doc):
    """ev, doc: (word Counter, number Counter). True if the evidence is recoverable from doc by the registered rule.
    Returns None when the evidence has nothing measurable."""
    ew, en = ev; nw, nn = sum(ew.values()), sum(en.values())
    if nw < 5 and nn < 1: return None
    ok = True
    if nw >= 5: ok = ok and S0.recall(ew, doc[0]) >= 0.8
    if nn >= 1: ok = ok and S0.recall(en, doc[1]) >= 1.0
    return ok


def field(q, *names):
    for n in names:
        if n in q and q[n] is not None: return q[n]
    return ""


class TO(Exception): pass
def _alarm(*a): raise TO()


def work(job):
    doc, pdf, gt_text, qs = job; signal.signal(signal.SIGALRM, _alarm)
    gt = S0.toks(S0.clean_gt(gt_text)); outs = {"gt_as_loader": gt}
    for lid in S0.LOADERS:
        signal.alarm(180)
        try: outs[lid] = S0.toks("\n".join(S0.load(lid, pdf)))
        except TO: outs[lid] = None
        except Exception: outs[lid] = None
        finally: signal.alarm(0)
    rows = []
    for q in qs:
        ev = S0.toks(S0.clean_gt(str(field(q, "evidence_context", "evidence"))))
        an = S0.toks(S0.clean_gt(str(field(q, "answers", "answer"))))
        g = passes(ev, gt); ga = passes((collections.Counter(), an[1]) if sum(an[1].values()) else an, gt)
        r = {"doc": doc, "id": field(q, "ID", "id"), "source": str(field(q, "evidence_source")).lower(), "scorable": g is True, "answer_scorable": ga is True, "lost": {}, "answer_lost": {}}
        for lid, o in outs.items():
            if o is None: r["lost"][lid] = True; r["answer_lost"][lid] = True; continue
            r["lost"][lid] = (passes(ev, o) is False)
            r["answer_lost"][lid] = (passes((collections.Counter(), an[1]) if sum(an[1].values()) else an, o) is False)
        rows.append(r)
    return rows


def summarize(rows, image_only):
    arms = ["gt_as_loader"] + S0.LOADERS; out = {"questions": len(rows), "per_loader": {}, "by_source": {}, "answer_level": {}}
    sc = [r for r in rows if r["scorable"]]; out["questions_scorable"] = len(sc)
    prim = [r for r in sc if r["source"] in PRIMARY and r["doc"] not in image_only]
    out["questions_primary_text_layer"] = len(prim); files = sorted({r["doc"] for r in prim}); out["files_primary_text_layer"] = len(files)
    out["files_image_only_excluded"] = len({r["doc"] for r in sc if r["doc"] in image_only})
    for lid in arms:
        fl = {d: False for d in files}; kq = 0
        for r in prim:
            if r["lost"][lid]: fl[r["doc"]] = True; kq += 1
        k, n = sum(fl.values()), len(fl); lo, hi = cp(k, n) if n else (None, None); qlo, qhi = cp(kq, len(prim)) if prim else (None, None)
        out["per_loader"][lid] = {"files_with_lost_evidence": k, "n_files": n, "share_files": (k / n if n else None), "cp95_files": [lo, hi],
                                  "questions_lost": kq, "n_questions": len(prim), "share_questions": (kq / len(prim) if prim else None), "cp95_questions": [qlo, qhi]}
    for src in sorted({r["source"] for r in sc}):
        pool = [r for r in sc if r["source"] == src and r["doc"] not in image_only]
        out["by_source"][src] = {"n": len(pool), **{lid: sum(r["lost"][lid] for r in pool) for lid in arms}}
    asc = [r for r in rows if r["answer_scorable"] and r["doc"] not in image_only and r["source"] in PRIMARY]
    out["answer_level"] = {"n": len(asc), **{lid: sum(r["answer_lost"][lid] for r in asc) for lid in arms}}
    g = out["per_loader"]["gt_as_loader"]; out["H0"] = bool(g["n_questions"] and g["share_questions"] <= 0.02)
    out["P1q"] = bool(out["H0"] and any(v["share_files"] is not None and v["share_files"] >= 0.05 and v["cp95_files"][0] > 0.02 for l, v in out["per_loader"].items() if l != "gt_as_loader"))
    out["verdict"] = ("HARNESS: RULE NOT VALID (gt arm loses evidence)" if not out["H0"] else
                      "P1q MET: a question's evidence is lost in >= 5% of text-layer files under one or more default loaders" if out["P1q"] else
                      "P1q NOT MET: page loss (stage 0) does not reach the evidence the questions need")
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--data"); ap.add_argument("--qa"); ap.add_argument("--rows"); ap.add_argument("--out")
    ap.add_argument("--workers", type=int, default=3); ap.add_argument("--limit", type=int, default=0); ap.add_argument("--selftest", action="store_true"); a = ap.parse_args()
    if a.selftest:
        gt = "Nonaccrual loans retained 842 689 22 percent of the northern region revenue total for the reporting period " * 2
        ev = S0.toks(S0.clean_gt("Nonaccrual loans retained $^{(\\mathrm{a})}$ & \\$ & 842 & \\$ & 689 & $22 \\%$"))
        full = S0.toks(gt); nonum = S0.toks(gt.replace("842", "")); empty = S0.toks("")
        ok = passes(ev, full) is True and passes(ev, nonum) is False and passes(ev, empty) is False and passes(S0.toks("a b"), full) is None
        lo, hi = cp(5, 100); ok = ok and abs(lo - 0.016432) < 1e-5 and abs(hi - 0.112835) < 1e-5 and 0.10 < cp(130, 1000)[0] < 0.115
        rows = [{"doc": "d%d" % (i // 2), "id": i, "source": "table", "scorable": True, "answer_scorable": True,
                 "lost": {l: (l == "pypdf" and i < 20) for l in ["gt_as_loader"] + S0.LOADERS}, "answer_lost": {l: False for l in ["gt_as_loader"] + S0.LOADERS}} for i in range(200)]
        s = summarize(rows, set()); ok = ok and s["H0"] and s["P1q"] and s["per_loader"]["pypdf"]["files_with_lost_evidence"] == 10 and s["per_loader"]["pdfplumber"]["files_with_lost_evidence"] == 0
        rows[0]["lost"]["gt_as_loader"] = True
        for r in rows[:10]: r["lost"]["gt_as_loader"] = True
        ok = ok and not summarize(rows, set())["H0"]
        print("SELFTEST 0B", "PASS" if ok else "FAIL"); sys.exit(0 if ok else 1)
    import pyarrow.parquet as pq
    qa_sha = hashlib.sha256(open(a.qa, "rb").read()).hexdigest(); qa = json.load(open(a.qa)); byq = collections.defaultdict(list)
    for q in qa: byq[str(field(q, "doc_name", "doc"))].append(q)
    t = pq.read_table(os.path.join(a.data, "OHR-Bench_v2.parquet"), columns=["doc_name", "page_idx", "gt_text"]).to_pylist(); docs = collections.defaultdict(list)
    for r in t: docs[r["doc_name"]].append((int(r["page_idx"]), r["gt_text"]))
    # image-only files by the stage-0 definition, from the stored stage-0 rows (not recomputed)
    wrm = collections.defaultdict(dict)
    for ln in open(a.rows):
        r = json.loads(ln); w = [p[2] for p in r["pages"] if p[2] is not None]; wrm[r["doc"]][r["loader"]] = (sum(w) / len(w)) if w else 0.0
    image_only = {d for d in wrm if max(wrm[d].values()) < 0.05}
    jobs = [(d, os.path.join(a.data, "pdfs", d + ".pdf"), "\n".join(x for _, x in sorted(docs[d])), byq[d]) for d in sorted(byq) if d in docs and os.path.exists(os.path.join(a.data, "pdfs", d + ".pdf"))]
    unmatched = sorted(d for d in byq if d not in docs)
    if a.limit: jobs = jobs[:: max(1, len(jobs) // a.limit)][: a.limit]
    os.makedirs(a.out, exist_ok=True); rows = []; t0 = time.time()
    with Pool(a.workers) as p, open(os.path.join(a.out, "ch0b_rows.jsonl"), "w") as f:
        for res in p.imap_unordered(work, jobs):
            for r in res: f.write(json.dumps(r) + "\n"); rows.append(r)
    s = summarize(rows, image_only); s.update({"qa_sha256": qa_sha, "qa_questions_in_file": len(qa), "docs_with_questions": len(byq), "docs_unmatched": len(unmatched), "docs_run": len(jobs), "limit": a.limit, "secs": time.time() - t0})
    json.dump(s, open(os.path.join(a.out, "ch0b_summary.json"), "w"), indent=1); print(json.dumps(s, indent=1)); print("DONE0B questions=%d docs=%d" % (len(rows), len(jobs)))


if __name__ == "__main__":
    main()
