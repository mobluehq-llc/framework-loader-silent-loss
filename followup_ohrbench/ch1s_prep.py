#!/usr/bin/env python3
"""CH1s prep (CPU only, no model): builds the stage-1 SLICE sample and the four contexts per question (D default pypdf index, S repair, O oracle, H sham),
exactly as CH1r did, but with a STRATIFIED sample of the whole pool: ALL lost-evidence questions (census) + a seeded random sample of the not-lost ones.
Imports ch1_common.py UNCHANGED (sha256 pinned below). See PLAN_CH1S.md.
Usage: ch1s_prep.py --data DIR --qa JSON --rows CH0_ROWS --cache DIR --out DIR [--n-notlost 1200] [--wake-lost 150] [--wake-notlost 250] [--doc-limit K] [--min-lost 60] | --selftest
Writes: sample.jsonl rows.jsonl contexts.jsonl meta.json  (+ the same with suffix _w for the wake subset)  verdict.txt (VERDICT=READY|HARNESS). Prints FINISHED. Exit 0 READY, 2 HARNESS."""
import argparse, collections, hashlib, json, os, random, resource, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
COMMON_SHA = "42f0419a6daaa3d375151dbe250fba2a545b2c8c3c464e3904bd4d21a0bc6cca"
def _sha(p):
    h = hashlib.sha256(); h.update(open(p, "rb").read()); return h.hexdigest()
if _sha(os.path.join(HERE, "ch1_common.py")) != COMMON_SHA: raise SystemExit("HARNESS: ch1_common.py hash MISMATCH")
sys.path.insert(0, HERE)
import ch1_common as C

NOTLOST_SEED, LOST_SEED = C.SEED + 12, C.SEED + 11


def split_wake(rows_by_stratum, wl, wn):
    """Pure function: wake subset = first wl lost (shuffle order) + first wn not-lost (draw order)."""
    return {"lost": [r for r in rows_by_stratum["lost"] if r["ord"] < wl], "notlost": [r for r in rows_by_stratum["notlost"] if r["ord"] < wn]}


def pick(L, N, n_notlost):
    """Census of the lost stratum in a seeded shuffle order; seeded random draw (in draw order) of the not-lost stratum. Pure."""
    L = sorted(L, key=lambda r: r["id"]); N = sorted(N, key=lambda r: r["id"])
    order = list(L); random.Random(LOST_SEED).shuffle(order)
    ls = [dict(r, ord=i) for i, r in enumerate(order)]
    drawn = random.Random(NOTLOST_SEED).sample(N, min(n_notlost, len(N)))
    ns = [dict(r, ord=i) for i, r in enumerate(drawn)]
    return ls, ns


def selftest():
    ok = True
    L = [{"id": "L%03d" % i} for i in range(40)]; N = [{"id": "N%03d" % i} for i in range(300)]
    ls, ns = pick(L, N, 100); ls2, ns2 = pick(L, N, 100)
    ok &= len(ls) == 40 and len(ns) == 100 and ls == ls2 and ns == ns2 and sorted(r["ord"] for r in ls) == list(range(40)) and len({r["id"] for r in ns}) == 100
    w = split_wake({"lost": ls, "notlost": ns}, 10, 25); ok &= len(w["lost"]) == 10 and len(w["notlost"]) == 25
    ok &= len(pick(L, N, 1000)[1]) == 300
    print("SELFTEST CH1S_PREP", "PASS" if ok else "FAIL"); return ok


def harness(out, msg):
    os.makedirs(out, exist_ok=True); open(os.path.join(out, "verdict.txt"), "w").write("VERDICT=HARNESS\nHARNESS: %s\n" % msg)
    print("VERDICT=HARNESS", msg); print("FINISHED"); sys.exit(2)


def main():
    ap = argparse.ArgumentParser()
    for k in ("--data", "--qa", "--rows", "--cache", "--out"): ap.add_argument(k)
    ap.add_argument("--n-notlost", type=int, default=1200); ap.add_argument("--wake-lost", type=int, default=150); ap.add_argument("--wake-notlost", type=int, default=250)
    ap.add_argument("--doc-limit", type=int, default=0); ap.add_argument("--min-lost", type=int, default=C.MIN_LOST); ap.add_argument("--selftest", action="store_true"); a = ap.parse_args()
    if a.selftest: sys.exit(0 if (C.selftest() and selftest()) else 1)
    t0 = time.time(); out = a.out; os.makedirs(out, exist_ok=True)
    for p in (a.qa, a.rows, os.path.join(a.data, "OHR-Bench_v2.parquet")):
        if not os.path.exists(p): harness(out, "input missing: " + p)
    qa_sha = C.sha256_file(a.qa); pq_sha = C.sha256_file(os.path.join(a.data, "OHR-Bench_v2.parquet"))
    if qa_sha != C.QA_SHA: harness(out, "qas_v2.json sha256 MISMATCH")
    if pq_sha != C.PARQUET_SHA: harness(out, "parquet sha256 MISMATCH")
    import pyarrow.parquet as pq
    gtpages = collections.defaultdict(dict)
    for r in pq.read_table(os.path.join(a.data, "OHR-Bench_v2.parquet"), columns=["doc_name", "page_idx", "gt_text"]).to_pylist(): gtpages[r["doc_name"]][int(r["page_idx"])] = r["gt_text"] or ""
    wrm = collections.defaultdict(dict); flagged = collections.defaultdict(set)
    for ln in open(a.rows):
        r = json.loads(ln); w = [p[2] for p in r["pages"] if p[2] is not None]; wrm[r["doc"]][r["loader"]] = (sum(w) / len(w)) if w else 0.0
        if r["loader"] == "pypdf": flagged[r["doc"]] = {p[0] for p in r["pages"] if p[1]}
    image_only = {d for d in wrm if max(wrm[d].values()) < 0.05}
    docs_all = sorted(d for d in gtpages if os.path.exists(os.path.join(a.data, "pdfs", d + ".pdf")))
    if not docs_all or not image_only: harness(out, "no documents or no stage-0 rows read")
    text_docs = [d for d in docs_all if d not in image_only and d in wrm]
    if a.doc_limit: text_docs = text_docs[:: max(1, len(text_docs) // a.doc_limit)][: a.doc_limit]
    text_set = set(text_docs)
    cpath = lambda d: os.path.join(a.cache, d.replace("/", "__") + ".txt")
    miss = [d for d in text_docs if not os.path.exists(cpath(d))]
    if miss: harness(out, "pypdf text cache missing for %d docs (run CH1r first)" % len(miss))
    errs_cached = sum(1 for d in text_docs if os.path.exists(cpath(d) + ".err"))
    qa = json.load(open(a.qa)); acc = collections.Counter(); pool = []; byd = collections.defaultdict(list)
    for q in qa: byd[q["doc_name"]].append(q)
    for d in sorted(byd):
        if d not in text_set: acc["question_in_image_only_or_unused_doc"] += len(byd[d]); continue
        dtok = None
        for q in byd[d]:
            if str(q["evidence_source"]).lower() not in C.PRIMARY: acc["not_text_or_table"] += 1; continue
            pg = C.pages_of(q)
            if not pg or any(p not in gtpages[d] for p in pg): acc["evidence_page_unresolvable"] += 1; continue
            ev = C.kt(C.evtext(q), "gt")
            if C.passes(ev, C.kt("\n".join(gtpages[d][p] for p in pg), "gt")) is not True: acc["evidence_not_on_gt_pages_unscorable"] += 1; continue
            if dtok is None: dtok = C.S0.toks(open(cpath(d), encoding="utf-8").read())
            lost = C.passes(ev, dtok) is not True
            pool.append({"id": q["ID"], "doc": d, "domain": d.split("/")[0], "question": q["questions"], "answers": q["answers"], "answer_form": q["answer_form"], "source": str(q["evidence_source"]).lower(),
                         "evidence": C.evtext(q), "pages": pg, "lost": lost})
    L = [r for r in pool if r["lost"]]; N = [r for r in pool if not r["lost"]]
    ls, ns = pick(L, N, a.n_notlost)
    print("pool: %d lost (census), %d not lost; sample %d + %d" % (len(L), len(N), len(ls), len(ns)), flush=True)
    if len(L) < a.min_lost: harness(out, "only %d lost-evidence questions in the pool, need >= %d" % (len(L), a.min_lost))
    sample = ls + ns
    for r in sample:
        if r["lost"]:
            r["sham_pages"] = C.draw_sham(r["id"], list(gtpages[r["doc"]]), set(r["pages"]), flagged[r["doc"]], gtpages[r["doc"]], len(r["pages"])); r["sham_short"] = len(r["sham_pages"]) < len(r["pages"])
        else: r["sham_pages"], r["sham_short"] = [], False
    res, ctxs = {}, {}
    for dom in sorted({r["domain"] for r in sample}):
        qs = [r for r in sample if r["domain"] == dom]; dd = [d for d in text_docs if d.split("/")[0] == dom]; texts, rng_of = [], {}
        for d in dd:
            s = len(texts); texts += C.chunks(open(cpath(d), encoding="utf-8").read()); rng_of[d] = (s, len(texts))
        D = C.BM25(texts, "raw"); print("domain %s: D index %d chunks, %d questions (%.0fs)" % (dom, D.N, len(qs), time.time() - t0), flush=True)
        for r in qs:
            qt = list(dict.fromkeys(C.bm_tokens(r["question"]))); ev = C.kt(r["evidence"], "gt")
            xs = [(c, "gt") for p in r["pages"] if r["lost"] for c in C.chunks(gtpages[r["doc"]][p])]
            xh = [(c, "gt") for p in r["sham_pages"] for c in C.chunks(gtpages[r["doc"]][p])]
            rd = D.rank(qt); dtk = [C.text_kind(D, (), x) for x in rd]
            stk = [C.text_kind(D, xs, x) for x in D.rank(qt, xs)] if xs else dtk
            htk = [C.text_kind(D, xh, x) for x in D.rank(qt, xh)] if xh else dtk
            s0, s1 = rng_of[r["doc"]]; bi = C.overlap_best(ev, texts[s0:s1]); forced = None if bi is None else s0 + bi
            otk = dtk if forced is None or forced in {x[1] for x in rd if x[0] == "b"} else [(texts[forced], "raw")] + dtk[:C.TOPK - 1]
            res[r["id"]] = {"id": r["id"], "domain": dom, "doc": r["doc"], "lost": r["lost"], "ord": r["ord"], "n_extra_S": len(xs), "n_extra_H": len(xh), "sham_short": r["sham_short"],
                            "hit": {"D": C.evidence_in(ev, dtk), "S": C.evidence_in(ev, stk), "O": C.evidence_in(ev, otk), "H": C.evidence_in(ev, htk)}}
            ctxs[r["id"]] = {"id": r["id"], "D": [t for t, _ in dtk], "S": [t for t, _ in stk], "O": [t for t, _ in otk], "H": [t for t, _ in htk]}
        del D, texts
        gtexts = []
        for d in sorted(x for x in gtpages if x.split("/")[0] == dom): gtexts += C.chunks("\n".join(gtpages[d][p] for p in sorted(gtpages[d])))
        G = C.BM25(gtexts, "gt")
        for r in qs: res[r["id"]]["hit"]["G"] = C.evidence_in(C.kt(r["evidence"], "gt"), [C.text_kind(G, (), x) for x in G.rank(list(dict.fromkeys(C.bm_tokens(r["question"]))))])
        del G, gtexts
    g_rate = sum(res[r["id"]]["hit"]["G"] for r in sample) / len(sample)
    meta = {"qa_sha256": qa_sha, "parquet_sha256": pq_sha, "stage0_sha256": C.S0_SHA, "common_sha256": COMMON_SHA, "pool_lost": len(L), "pool_notlost": len(N), "excluded": dict(acc), "docs_text_layer_used": len(text_docs),
            "image_only_docs": len(image_only), "pypdf_errors_cached": errs_cached, "n_arg_notlost": a.n_notlost, "doc_limit": a.doc_limit, "seeds": {"lost_shuffle": LOST_SEED, "notlost_draw": NOTLOST_SEED, "sham": C.SEED}, "G_rate_all": g_rate,
            "secs": time.time() - t0, "max_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024}

    def emit(suffix, keepL, keepN, m):
        ids = {r["id"] for r in keepL + keepN}; sm = sorted([r for r in sample if r["id"] in ids], key=lambda r: r["id"])
        C.jsonl_write(os.path.join(out, "sample%s.jsonl" % suffix), sm); C.jsonl_write(os.path.join(out, "rows%s.jsonl" % suffix), [res[r["id"]] for r in sm]); C.jsonl_write(os.path.join(out, "contexts%s.jsonl" % suffix), [ctxs[r["id"]] for r in sm])
        m = dict(m, suffix=suffix, n_lost=len(keepL), n_notlost=len(keepN))
        for k in ("sample", "rows", "contexts"): m[k + "_sha256"] = C.sha256_file(os.path.join(out, "%s%s.jsonl" % (k, suffix)))
        json.dump(m, open(os.path.join(out, "meta%s.json" % suffix), "w"), indent=1); return m
    mf = emit("", ls, ns, meta); w = split_wake({"lost": ls, "notlost": ns}, a.wake_lost, a.wake_notlost); mw = emit("_w", w["lost"], w["notlost"], meta)
    ok = g_rate >= 0.60 and len(L) >= a.min_lost
    with open(os.path.join(out, "verdict.txt"), "w") as f:
        f.write("VERDICT=%s\n%s\n" % ("READY" if ok else "HARNESS", "G_rate_all >= 0.60 (retriever measurable)" if ok else "HARNESS: full-gt index retrieves evidence for under 60% of the sample"))
        for suf, m in (("", mf), ("_w", mw)):
            f.write("META%s_SHA256=%s\n" % (suf, C.sha256_file(os.path.join(out, "meta%s.json" % suf))))
    print(json.dumps({k: meta[k] for k in ("pool_lost", "pool_notlost", "docs_text_layer_used", "secs", "max_rss_mb")})); print("VERDICT=" + ("READY" if ok else "HARNESS")); print("FINISHED"); sys.exit(0 if ok else 2)


if __name__ == "__main__": main()
