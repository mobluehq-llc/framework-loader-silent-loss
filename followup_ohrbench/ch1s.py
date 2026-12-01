#!/usr/bin/env python3
"""CH1s / CH1w: stage-1 SLICE, answer level, attribution of default-pipeline failures to ingestion loss vs present-but-not-used (PLAN_CH1S.md).
Inputs: the output of ch1s_prep.py (sample, rows with retrieval hit flags, contexts for arms D S O H), hash-pinned by --meta-sha. Frozen pieces reused UNCHANGED and hash-pinned:
ch1_common.py (design), ch1p.py (prompt, call options, scorer). One open model per invocation, temperature 0.
Usage: ch1s.py run --prep DIR --meta-sha SHA [--suffix ""|_w] --out DIR --host H:P --model M --label NAME [--max-hours 5.5] [--max-calls N] [--exit0] [--allow-unpinned]
       ch1s.py mock --prep DIR --mode oracle|blind|anychange --portfile F [--ttl 600]     (stub server for smoke tests; exits by itself after --ttl seconds)
       ch1s.py selftest
Writes manifest.jsonl (resumable), summary.json, verdict.txt (first line VERDICT=MET|NOT MET|HARNESS). Last line FINISHED. Exit 0 MET/NOT MET, 2 HARNESS (0 with --exit0)."""
import argparse, collections, hashlib, json, os, random, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
PINS = {"ch1_common.py": "42f0419a6daaa3d375151dbe250fba2a545b2c8c3c464e3904bd4d21a0bc6cca", "ch1p.py": "70c690887f6738f852fb3c3e639350f94299c9f1970d45ebb3e618203159c27c", "ch_stage0.py": "6b688e2240418fad3c0629dc94a248eba2cb44cf0aede59e2dc9be120c6a8f60"}
for _f, _s in PINS.items():
    _g = hashlib.sha256(open(os.path.join(HERE, _f), "rb").read()).hexdigest()
    if _g != _s: raise SystemExit("HARNESS: %s hash MISMATCH want %s got %s" % (_f, _s, _g))
sys.path.insert(0, HERE)
import ch1_common as C
import ch1p as P

ARMS = ["D", "S", "O", "H"]
FLOOR = 0.05            # B1: lower 95% limit of the ingestion share
SHAM_MAX, SHAM_HI = 0.05, 0.10   # B2
B_BOOT = 3000
MAX_FAIL_FRAC = 0.05    # failed or empty real calls, above this: HARNESS
MIN_LOST_WRONG, MIN_WRONG = 40, 100
KEYS = ["dw", "I", "SHAM", "LNF_ret", "LNF_miss", "HF", "R_reason", "R_retr_rescued", "R_retr", "Srec", "Orec", "Hcons_L", "LW"]


def classify(lost, hit, ok, fail):
    """Mutually exclusive class of a D-wrong question (None if D is right). A failed or empty D call counts WRONG. Conservative: any failure puts it in HF (denominator only)."""
    if ok["D"] and not fail["D"]: return None
    if lost:
        if fail["D"] or fail["S"] or fail["H"]: return "HF"
        if ok["S"]: return "SHAM" if ok["H"] else "I"
        return "LNF_ret" if hit["S"] else "LNF_miss"
    if fail["D"]: return "HF"
    if hit["D"]: return "R_reason"
    return "R_retr_rescued" if (ok["O"] and not fail["O"]) else "R_retr"


def contributions(r):
    """Weighted contribution vector of one question. r: {lost, w, hit, ok, fail}."""
    v = dict.fromkeys(KEYS, 0.0); ok, fail = r["ok"], r["fail"]; w = r["w"]
    cls = classify(r["lost"], r["hit"], ok, fail)
    if cls is None: return v, None
    v["dw"] = w; v[cls] = w
    if ok["S"] and not fail["S"]: v["Srec"] = w
    if ok["O"] and not fail["O"]: v["Orec"] = w
    if r["lost"]:
        v["LW"] = w
        if ok["H"] or fail["H"]: v["Hcons_L"] = w          # a failed or empty H call counts as RECOVERED (against the claim)
    return v, cls


def boot(per_doc, stat, B=B_BOOT, seed=C.SEED + 21):
    """Cluster bootstrap over DOCUMENTS (all sampled questions of a drawn document come with it). per_doc: list of dicts of KEYS sums. stat(sums)->float."""
    n = len(per_doc); rng = random.Random(seed); out = []; cols = {k: [d[k] for d in per_doc] for k in KEYS}
    for _ in range(B):
        idx = rng.choices(range(n), k=n); s = {k: sum(cols[k][i] for i in idx) for k in KEYS}; out.append(stat(s))
    out.sort(); return out[int(0.025 * B)], out[int(0.975 * B) - 1]


def ratio(a, b): return lambda s: (s[a] / s[b]) if s[b] > 0 else 0.0


def decide(rows, nreal, nfail_real, complete, meta):
    """rows: per-question dicts {id, doc, lost, w, hit, ok, fail}. Returns (verdict, detail). Pure; selftested."""
    d = {"n_questions": len(rows), "n_lost": sum(r["lost"] for r in rows), "n_notlost": sum(not r["lost"] for r in rows), "real_calls": nreal, "failed_or_empty_calls": nfail_real}
    if not complete: d["reason"] = "HARNESS: run incomplete (missing arm responses)"; return "HARNESS", d
    if nreal and nfail_real / nreal > MAX_FAIL_FRAC: d["reason"] = "HARNESS: %d of %d real calls failed or empty (> 5%%)" % (nfail_real, nreal); return "HARNESS", d
    tot = dict.fromkeys(KEYS, 0.0); per = collections.defaultdict(lambda: dict.fromkeys(KEYS, 0.0)); cnt = collections.Counter()
    for r in rows:
        v, cls = contributions(r)
        for k in KEYS: tot[k] += v[k]; per[r["doc"]][k] += v[k]
        if cls: cnt[cls] += 1
    d["unweighted_class_counts"] = dict(cnt); d["weighted_totals"] = tot
    lw = sum(1 for r in rows if r["lost"] and classify(r["lost"], r["hit"], r["ok"], r["fail"]) is not None); nw = sum(cnt.values())
    d["D_wrong_lost_unweighted"], d["D_wrong_all_unweighted"] = lw, nw
    if lw < MIN_LOST_WRONG or nw < MIN_WRONG: d["reason"] = "HARNESS: only %d D-wrong lost-evidence and %d D-wrong questions (need %d / %d)" % (lw, nw, MIN_LOST_WRONG, MIN_WRONG); return "HARNESS", d
    docs = [per[k] for k in sorted(per)]; dw = tot["dw"]
    share = {k: tot[k] / dw for k in ("I", "SHAM", "LNF_ret", "LNF_miss", "HF", "R_reason", "R_retr_rescued", "R_retr")}; d["share_of_D_wrong_weighted"] = share
    d["SI"] = dict(zip(("point", "lo95", "hi95"), (share["I"],) + boot(docs, ratio("I", "dw"))))
    d["SR_present_in_top5_wrong"] = dict(zip(("point", "lo95", "hi95"), (share["R_reason"],) + boot(docs, ratio("R_reason", "dw"), seed=C.SEED + 22)))
    d["SQ_present_not_retrieved"] = {"point": share["R_retr"] + share["R_retr_rescued"]}
    d["SI_minus_SR"] = dict(zip(("point", "lo95", "hi95"), (share["I"] - share["R_reason"],) + boot(docs, lambda s: (s["I"] - s["R_reason"]) / s["dw"] if s["dw"] > 0 else 0.0, seed=C.SEED + 23)))
    d["H_recovered_share_lost_wrong"] = dict(zip(("point", "lo95", "hi95"), (tot["Hcons_L"] / tot["LW"],) + boot(docs, ratio("Hcons_L", "LW"), seed=C.SEED + 24)))
    d["S_rec_over_D_wrong"] = tot["Srec"] / dw; d["O_rec_over_D_wrong"] = tot["Orec"] / dw
    d["S_minus_025O_over_D_wrong"] = dict(zip(("point", "lo95", "hi95"), ((tot["Srec"] - 0.25 * tot["Orec"]) / dw,) + boot(docs, lambda s: (s["Srec"] - 0.25 * s["Orec"]) / s["dw"] if s["dw"] > 0 else 0.0, seed=C.SEED + 25)))
    d["S_minus_010O_over_D_wrong"] = dict(zip(("point", "lo95", "hi95"), ((tot["Srec"] - 0.10 * tot["Orec"]) / dw,) + boot(docs, lambda s: (s["Srec"] - 0.10 * s["Orec"]) / s["dw"] if s["dw"] > 0 else 0.0, seed=C.SEED + 26)))
    d["bars"] = {"B1": d["SI"]["lo95"] >= FLOOR, "B2": d["H_recovered_share_lost_wrong"]["point"] <= SHAM_MAX and d["H_recovered_share_lost_wrong"]["hi95"] <= SHAM_HI,
                 "B3": d["SI_minus_SR"]["lo95"] > 0, "B4a": d["S_minus_025O_over_D_wrong"]["point"] >= 0, "B4b": d["S_minus_010O_over_D_wrong"]["lo95"] > 0}
    d["bars"] = {k: bool(v) for k, v in d["bars"].items()}; d["MATERIAL_point_ge_10pct"] = bool(d["SI"]["point"] >= 0.10)
    v = "MET" if (d["bars"]["B1"] and d["bars"]["B2"]) else "NOT MET"
    d["reason"] = "B1(SI lo95>=%.2f)=%s B2(sham)=%s | B3(SI>SR)=%s B4a=%s B4b=%s | SI=%.3f [%.3f,%.3f]" % (FLOOR, d["bars"]["B1"], d["bars"]["B2"], d["bars"]["B3"], d["bars"]["B4a"], d["bars"]["B4b"], d["SI"]["point"], d["SI"]["lo95"], d["SI"]["hi95"])
    return v, d


def write_verdict(out, v, d, extra=()):
    with open(os.path.join(out, "verdict.txt"), "w") as f:
        f.write("VERDICT=%s\n%s\n" % (v, d.get("reason", "")))
        for k, b in sorted(d.get("bars", {}).items()): f.write("BAR_%s=%s\n" % (k, "MET" if b else "NOT MET"))
        for e in extra: f.write(e + "\n")


def build_rows(sample, rows, man, meta):
    """Per-question records from manifest + prep. Returns (rows, nreal, nfail_real, complete)."""
    wL = meta["pool_lost"] / meta["n_lost"] if meta["n_lost"] else 0.0; wN = meta["pool_notlost"] / meta["n_notlost"] if meta["n_notlost"] else 0.0
    hitrow = {r["id"]: r for r in rows}; out = []; complete = True
    for q in sample:
        ok, fail = {}, {}
        for arm in ARMS:
            r = man.get("%s|%s" % (arm, q["id"]))
            if r is not None and r.get("reused_from"): r = man.get(r["reused_from"])
            if r is None: complete = False; ok[arm], fail[arm] = False, True; continue
            fail[arm] = bool(r.get("error")) or not str(r.get("response") or "").strip(); ok[arm] = (not fail[arm]) and P.score(q["answers"], r.get("response"))
        out.append({"id": q["id"], "doc": q["doc"], "lost": bool(q["lost"]), "w": wL if q["lost"] else wN, "hit": hitrow[q["id"]]["hit"], "ok": ok, "fail": fail})
    real = [r for r in man.values() if r.get("reused_from") is None and r["id"] in hitrow]
    nfail = sum(1 for r in real if r.get("error") or not str(r.get("response") or "").strip())
    return out, len(real), nfail, complete


def harness(out, msg, exit0=False):
    os.makedirs(out, exist_ok=True); open(os.path.join(out, "verdict.txt"), "w").write("VERDICT=HARNESS\nHARNESS: %s\n" % msg); print("VERDICT=HARNESS", msg); print("FINISHED"); sys.exit(0 if exit0 else 2)


def run(a):
    out = a.out; os.makedirs(out, exist_ok=True); t0 = time.time(); sfx = a.suffix; H = lambda m: harness(out, m, a.exit0)
    mp = os.path.join(a.prep, "meta%s.json" % sfx)
    if not os.path.exists(mp): H("meta%s.json missing" % sfx)
    if a.meta_sha:
        if C.sha256_file(mp) != a.meta_sha: H("meta%s.json sha256 MISMATCH want %s got %s" % (sfx, a.meta_sha, C.sha256_file(mp)))
    elif not a.allow_unpinned: H("--meta-sha is required")
    meta = json.load(open(mp))
    for k in ("sample", "rows", "contexts"):
        p = os.path.join(a.prep, "%s%s.jsonl" % (k, sfx))
        if not os.path.exists(p) or C.sha256_file(p) != meta[k + "_sha256"]: H("%s%s.jsonl missing or hash MISMATCH vs meta" % (k, sfx))
    if meta.get("common_sha256") != PINS["ch1_common.py"]: H("prep was made with a different ch1_common.py")
    sample = C.jsonl_read(os.path.join(a.prep, "sample%s.jsonl" % sfx)); rows = C.jsonl_read(os.path.join(a.prep, "rows%s.jsonl" % sfx)); ctx = {r["id"]: r for r in C.jsonl_read(os.path.join(a.prep, "contexts%s.jsonl" % sfx))}
    if len(sample) != meta["n_lost"] + meta["n_notlost"] or len(rows) != len(sample): H("sample size does not match meta")
    mpath = os.path.join(out, "manifest.jsonl"); man = {}
    if os.path.exists(mpath):
        for l in open(mpath):
            if l.strip(): r = json.loads(l); man[r["key"]] = r
    calls = 0; stopped = False
    with open(mpath, "a") as mf:
        for q in sample:
            if a.max_hours and (time.time() - t0) > a.max_hours * 3600: stopped = True; break
            seen = {}
            for arm in ARMS:
                key = "%s|%s" % (arm, q["id"]); prompt = P.build_prompt(ctx[q["id"]][arm], q["question"]); sh = hashlib.sha256(prompt.encode()).hexdigest()
                if key in man: seen.setdefault(sh, key); continue
                if sh in seen: r = {"key": key, "arm": arm, "id": q["id"], "prompt_sha": sh, "reused_from": seen[sh]}
                else:
                    if a.max_calls and calls >= a.max_calls: stopped = True; continue
                    resp, err = P.call(a.host, a.model, prompt); calls += 1
                    r = {"key": key, "arm": arm, "id": q["id"], "prompt_sha": sh, "response": resp, "error": err, "reused_from": None}
                    if calls % 50 == 0: print("calls %d (%.0fs)" % (calls, time.time() - t0), flush=True)
                seen.setdefault(sh, key); man[key] = r; mf.write(json.dumps(r, ensure_ascii=False) + "\n"); mf.flush()
    recs, nreal, nfail, complete = build_rows(sample, rows, man, meta)
    if stopped: complete = False
    v, d = decide(recs, nreal, nfail, complete, meta)
    d.update({"label": a.label, "model": a.model, "host": a.host, "options": P.OPTS, "meta": {k: meta[k] for k in ("pool_lost", "pool_notlost", "n_lost", "n_notlost", "G_rate_all", "doc_limit")}, "meta_sha256": C.sha256_file(mp),
              "reused_calls": sum(1 for r in man.values() if r.get("reused_from")), "secs_this_invocation": time.time() - t0, "calls_this_invocation": calls,
              "accuracy_by_arm_lost": {x: sum(r["ok"][x] for r in recs if r["lost"]) / max(1, sum(r["lost"] for r in recs)) for x in ARMS},
              "accuracy_by_arm_notlost": {x: sum(r["ok"][x] for r in recs if not r["lost"]) / max(1, sum(not r["lost"] for r in recs)) for x in ARMS},
              "acc_given_D_hit_notlost": (lambda s: (sum(r["ok"]["D"] for r in s) / len(s)) if s else None)([r for r in recs if not r["lost"] and r["hit"]["D"]]), "empty_or_failed_by_arm": {x: sum(r["fail"][x] for r in recs) for x in ARMS}})
    json.dump(d, open(os.path.join(out, "summary.json"), "w"), indent=1)
    write_verdict(out, v, d, ["LABEL=" + a.label, "MODEL=" + a.model, "META_SHA256=" + d["meta_sha256"]])
    print(json.dumps({k: d.get(k) for k in ("reason", "SI", "SR_present_in_top5_wrong", "H_recovered_share_lost_wrong", "bars")}, indent=1)); print("VERDICT=" + v); print("FINISHED"); sys.exit(2 if (v == "HARNESS" and not a.exit0) else 0)


def mock(a):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    sm = {r["id"]: r for r in C.jsonl_read(os.path.join(a.prep, "sample%s.jsonl" % a.suffix))}; rows = {r["id"]: r for r in C.jsonl_read(os.path.join(a.prep, "rows%s.jsonl" % a.suffix))}
    ctx = {r["id"]: r for r in C.jsonl_read(os.path.join(a.prep, "contexts%s.jsonl" % a.suffix))}; table = {}
    for qid, q in sm.items():
        dprompt = P.build_prompt(ctx[qid]["D"], q["question"])
        for arm in ARMS:
            pr = P.build_prompt(ctx[qid][arm], q["question"]); table.setdefault(pr, (q["answers"], rows[qid]["hit"][arm], pr != dprompt))
    mode = a.mode

    class Hd(BaseHTTPRequestHandler):
        def do_POST(s):
            p = json.loads(s.rfile.read(int(s.headers["Content-Length"])))["prompt"]; ans, hit, changed = table.get(p, ("?", False, False))
            resp = "unknown" if mode == "blind" else (str(ans) if (hit if mode == "oracle" else changed) else "unknown"); b = json.dumps({"response": resp}).encode()
            s.send_response(200); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
        def log_message(s, *x): pass
    srv = HTTPServer(("127.0.0.1", 0), Hd); srv.timeout = 5; open(a.portfile, "w").write("%d\n" % srv.server_address[1]); print("MOCK mode=%s port=%d ttl=%ds" % (mode, srv.server_address[1], a.ttl), flush=True)
    end = time.time() + a.ttl
    while time.time() < end: srv.handle_request()


def selftest():
    ok = True; rng = random.Random(7)

    def make(nL, nN, pS, pH, pDn, pOn, pDhitN=0.4, nd=60, wL=1.0, wN=7.0):
        rows = []
        for i in range(nL + nN):
            lost = i < nL; doc = "doc%d" % (i % nd)
            hit = {"D": (not lost) and rng.random() < pDhitN, "S": lost and rng.random() < 0.8, "O": False, "H": False}
            if lost:
                s = rng.random() < pS; h = rng.random() < pH; okd = False; oks = s; okh = h
                ok = {"D": False, "S": oks, "O": False, "H": okh}
            else:
                okd = rng.random() < pDn; ok = {"D": okd, "S": okd, "O": okd or rng.random() < pOn, "H": okd}
            rows.append({"id": str(i), "doc": doc, "lost": lost, "w": wL if lost else wN, "hit": hit, "ok": ok, "fail": {a: False for a in ARMS}})
        return rows
    meta = {}
    # planted positive: S recovers 70% of lost, sham 1% -> SI about 0.14 of D-wrong: B1 and B2 MET
    v1, d1 = decide(make(450, 800, 0.70, 0.01, 0.45, 0.10), 3000, 0, True, meta)
    # planted negative: repair recovers nothing -> SI 0 -> NOT MET (B1 fails)
    v2, d2 = decide(make(450, 800, 0.00, 0.00, 0.45, 0.10), 3000, 0, True, meta)
    # planted sham contamination: S and H both recover 70% -> I=0 (SHAM class), B2 fails -> NOT MET
    v3, d3 = decide(make(450, 800, 0.70, 0.70, 0.45, 0.10), 3000, 0, True, meta)
    v4, _ = decide(make(450, 800, 0.70, 0.01, 0.45, 0.10), 3000, 200, True, meta)        # 6.7% failed calls
    v5, _ = decide(make(450, 800, 0.70, 0.01, 0.45, 0.10), 3000, 0, False, meta)         # incomplete
    v6, _ = decide(make(20, 30, 0.70, 0.01, 0.45, 0.10), 300, 0, True, meta)             # too few D-wrong
    ok &= (v1, v2, v3, v4, v5, v6) == ("MET", "NOT MET", "NOT MET", "HARNESS", "HARNESS", "HARNESS") and d1["bars"]["B1"] and d1["bars"]["B2"] and not d2["bars"]["B1"] and not d3["bars"]["B2"]
    # classification table
    t = lambda lost, hit, ok_, fail_=None: classify(lost, hit, dict(dict.fromkeys(ARMS, False), **ok_), dict(dict.fromkeys(ARMS, False), **(fail_ or {})))
    hh = {"D": False, "S": True, "O": False, "H": False}
    ok &= t(True, hh, {"S": True}) == "I" and t(True, hh, {"S": True, "H": True}) == "SHAM" and t(True, hh, {}) == "LNF_ret" and t(True, dict(hh, S=False), {}) == "LNF_miss"
    ok &= t(True, hh, {"S": True}, {"H": True}) == "HF" and t(True, hh, {"S": True}, {"D": True}) == "HF" and t(True, hh, {"D": True, "S": True}) is None and t(True, hh, {"D": True, "S": True}, {"D": True}) == "HF"
    ok &= t(False, dict(hh, D=True), {}) == "R_reason" and t(False, hh, {"O": True}) == "R_retr_rescued" and t(False, hh, {}) == "R_retr" and t(False, hh, {"D": True}) is None
    # conservative sham rule: a failed H call counts as recovered
    v, _ = contributions({"lost": True, "w": 1.0, "hit": hh, "ok": dict(dict.fromkeys(ARMS, False), S=True), "fail": dict(dict.fromkeys(ARMS, False), H=True)}); ok &= v["Hcons_L"] == 1.0 and v["I"] == 0.0 and v["HF"] == 1.0
    # weights: 1 lost I-question (w 1) and 1 not-lost wrong (w 7): SI share = 1/8
    rr = [{"id": "a", "doc": "x", "lost": True, "w": 1.0, "hit": hh, "ok": dict(dict.fromkeys(ARMS, False), S=True), "fail": dict.fromkeys(ARMS, False)}, {"id": "b", "doc": "y", "lost": False, "w": 7.0, "hit": hh, "ok": dict.fromkeys(ARMS, False), "fail": dict.fromkeys(ARMS, False)}]
    tot = sum(contributions(r)[0]["I"] for r in rr) / sum(contributions(r)[0]["dw"] for r in rr); ok &= abs(tot - 0.125) < 1e-12
    ok &= P.score("842", "$842 million") and not P.score("842", "unknown") and "Answer concisely" in P.build_prompt(["x"], "q?")
    print("SELFTEST CH1S", "PASS" if ok else "FAIL", v1, v2, v3, v4, v5, v6, "SI+ %.3f SI- %.3f" % (d1["SI"]["point"], d2["SI"]["point"]), "B2 sham %.3f" % d3["H_recovered_share_lost_wrong"]["point"]); return ok


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("cmd", choices=["run", "mock", "selftest"])
    for k in ("--prep", "--meta-sha", "--out", "--host", "--model", "--label", "--portfile", "--mode"): ap.add_argument(k)
    ap.add_argument("--suffix", default=""); ap.add_argument("--max-hours", type=float, default=0); ap.add_argument("--max-calls", type=int, default=0); ap.add_argument("--ttl", type=int, default=600)
    ap.add_argument("--exit0", action="store_true"); ap.add_argument("--allow-unpinned", action="store_true"); a = ap.parse_args()
    if a.cmd == "selftest": sys.exit(0 if (C.selftest() and selftest()) else 1)
    if a.cmd == "mock": mock(a); return
    for k in ("prep", "out", "host", "model", "label"):
        if not getattr(a, k): ap.error("--%s required" % k)
    run(a)


if __name__ == "__main__": main()
