#!/usr/bin/env python3
"""CH1p: answer-level pilot for CH stage 1 (PLAN_STAGE1_PILOT.md). Same 300 questions and the SAME top-5 contexts as CH1r (read from its out dir,
hash-checked), arms D, S, O, H, one open model on a trench ollama server. Resumable manifest (jsonl, key = arm|question ID).
Usage: ch1p.py --ctx CH1R_OUT --out DIR --host 127.0.0.1:11451 [--model llama3.1:8b-instruct-q4_K_M] [--max-calls N] [--allow-any-verdict]
       ch1p.py --selftest | ch1p.py --mock PORTFILE      (mock = tiny fake ollama for smoke tests; prints its pid)
Writes verdict.txt (VERDICT=GO|NOGO|HARNESS), summary.json. Prints FINISHED. Exit 0 GO/NOGO, 2 HARNESS.
Scoring is word-overlap (number match / token-F1 >= 0.6 / containment), NOT the benchmark's label scheme: C3 is not tested."""
import argparse, collections, json, os, re, sys, time, unicodedata, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ch1_common as C

ARMS = ["D", "S", "O", "H"]
OPTS = {"temperature": 0, "seed": C.SEED, "num_predict": 96, "num_ctx": 4096}
NUMG = re.compile(r"[-+]?\d+(?:\.\d+)?"); NUMR = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")


def build_prompt(ctx, question):
    body = "\n\n".join("[%d] %s" % (i + 1, c) for i, c in enumerate(ctx))
    return "Answer the question using the context. Answer concisely.\n\nContext:\n%s\n\nQuestion: %s\nAnswer:" % (body, question)


def norm(s): return " ".join(re.sub(r"[^\w\s]", " ", unicodedata.normalize("NFKC", str(s)).lower()).split())


def score(gold, resp):
    """Frozen scoring. Empty/None response is wrong. Numeric gold (a bare number, optional $ , %): any number in the response equals it.
    Otherwise token-F1 >= 0.6 or the normalised gold is contained (on token boundaries) in the normalised response."""
    if resp is None or not str(resp).strip(): return False
    g = str(gold).strip(); gs = re.sub(r"[\s$,%]", "", g)
    if NUMG.fullmatch(gs):
        gv = float(gs)
        for m in NUMR.findall(str(resp)):
            try: x = float(m.replace(",", ""))
            except ValueError: continue
            if abs(x - gv) <= 1e-9 * max(1.0, abs(gv)): return True
        return False
    gn, rn = norm(g), norm(resp)
    if not gn or not rn: return False
    if (" " + gn + " ") in (" " + rn + " "): return True
    gt, rt = gn.split(), rn.split(); com = sum((collections.Counter(gt) & collections.Counter(rt)).values())
    if com == 0: return False
    p, r = com / len(rt), com / len(gt); return 2 * p * r / (p + r) >= 0.6


def call(host, model, prompt, timeout=900, tries=3):
    body = json.dumps({"model": model, "prompt": prompt, "stream": False, "keep_alive": "30m", "options": OPTS}).encode()
    err = None
    for k in range(tries):
        try:
            rq = urllib.request.Request("http://%s/api/generate" % host, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(rq, timeout=timeout) as f: return json.loads(f.read().decode())["response"], None
        except Exception as e:
            err = "%s: %s" % (type(e).__name__, str(e)[:120]); time.sleep(10 * (k + 1))
    return None, err


def rate_ci(rec, fail, B=C.BOOT_B, seed=C.SEED):
    """Paired bootstrap over questions. rec/fail: per-question 0/1 lists. Returns (rate, lo, hi) of sum(rec)/sum(fail); resamples with zero D failures count as 0."""
    import random
    n = len(rec); rng = random.Random(seed); idx = range(n); out = []
    for _ in range(B):
        ii = rng.choices(idx, k=n); f = sum(fail[i] for i in ii); out.append(sum(rec[i] for i in ii) / f if f else 0.0)
    out.sort(); return sum(rec) / max(1, sum(fail)), out[int(0.025 * B)], out[int(0.975 * B) - 1]


def diff_ci(r1, r2, fail, B=C.BOOT_B, seed=C.SEED + 1):
    import random
    n = len(fail); rng = random.Random(seed); idx = range(n); out = []
    for _ in range(B):
        ii = rng.choices(idx, k=n); f = sum(fail[i] for i in ii); out.append((sum(r1[i] for i in ii) - sum(r2[i] for i in ii)) / f if f else 0.0)
    out.sort(); return (sum(r1) - sum(r2)) / max(1, sum(fail)), out[int(0.025 * B)], out[int(0.975 * B) - 1]


def decide(ok, ncalls, nfail_calls, complete):
    """ok: {arm: [0/1 per question]} aligned. Returns (verdict, detail)."""
    n = len(ok["D"]); fail = [1 - x for x in ok["D"]]; d = {"n_questions": n, "D_failures": sum(fail), "calls": ncalls, "failed_calls": nfail_calls}
    d["accuracy"] = {a: sum(ok[a]) / n for a in ARMS}
    rec = {a: [fail[i] * ok[a][i] for i in range(n)] for a in ARMS}; d["recovered"] = {a: sum(rec[a]) for a in ARMS}
    if not complete: d["reason"] = "HARNESS: run incomplete"; return "HARNESS", d
    if sum(fail) < 40: d["reason"] = "HARNESS: only %d D failures (< 40)" % sum(fail); return "HARNESS", d
    if ncalls and nfail_calls / ncalls > 0.05: d["reason"] = "HARNESS: %d of %d calls failed (> 5%%)" % (nfail_calls, ncalls); return "HARNESS", d
    for a in ("S", "O", "H"): d["rate_" + a] = dict(zip(("rate", "lo95", "hi95"), rate_ci(rec[a], fail)))
    d["S_minus_H"] = dict(zip(("rate", "lo95", "hi95"), diff_ci(rec["S"], rec["H"], fail)))
    d["C1p"] = bool(d["rate_H"]["rate"] <= 0.05 and d["rate_H"]["hi95"] <= 0.10)
    d["C2p"] = bool(d["rate_S"]["rate"] >= 0.10 and d["S_minus_H"]["lo95"] > 0)
    d["S_share_of_O_recovered"] = (d["recovered"]["S"] / d["recovered"]["O"]) if d["recovered"]["O"] else None
    d["reason"] = "C1p=%s C2p=%s (C3 not tested: word-overlap scoring)" % (d["C1p"], d["C2p"]); return ("GO" if d["C1p"] and d["C2p"] else "NOGO"), d


def mock(portfile):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    class H(BaseHTTPRequestHandler):
        def do_POST(s):
            p = json.loads(s.rfile.read(int(s.headers["Content-Length"])))["prompt"]; m = NUMR.search(p.split("Context:", 1)[-1]); b = json.dumps({"response": m.group(0) if m else ""}).encode()
            s.send_response(200); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
        def log_message(s, *a): pass
    srv = HTTPServer(("127.0.0.1", 0), H); open(portfile, "w").write("%d %d\n" % (srv.server_address[1], os.getpid())); print("MOCK pid=%d port=%d" % (os.getpid(), srv.server_address[1]), flush=True); srv.serve_forever()


def harness(out, msg):
    os.makedirs(out, exist_ok=True); open(os.path.join(out, "verdict.txt"), "w").write("VERDICT=HARNESS\nHARNESS: %s\n" % msg); print("VERDICT=HARNESS", msg); print("FINISHED"); sys.exit(2)


def main():
    ap = argparse.ArgumentParser()
    for k in ("--ctx", "--out", "--host", "--mock"): ap.add_argument(k)
    ap.add_argument("--model", default="llama3.1:8b-instruct-q4_K_M"); ap.add_argument("--max-calls", type=int, default=0); ap.add_argument("--allow-any-verdict", action="store_true"); ap.add_argument("--selftest", action="store_true"); a = ap.parse_args()
    if a.mock: mock(a.mock); return
    if a.selftest:
        S = score; ok = C.selftest()
        ok &= S("842", "The total was $842 million.") and not S("842", "84") and not S("842", "") and S("1,234", "1234.0") and S("57", "57%") and not S("57", "no number") and not S("0.5", None)
        ok &= S("Clifton Campus", "It is the Clifton Campus.") and S("Yes", "Yes, it did.") and not S("Yes", "No.") and S("Oleksandr Usyk", "Usyk Oleksandr") and not S("Oleksandr Usyk", "Tyson Fury") and S("江苏省", "江苏省")
        ok &= S("Three (3) Business Days", "three 3 business days") and not S("US $250,000.00", "I do not know")
        ok &= "Answer concisely" in build_prompt(["a"], "q?") and rate_ci([1] * 10 + [0] * 90, [1] * 100)[0] == 0.1
        mk = lambda s, h: {"D": [0] * 60 + [1] * 240, "S": [1] * 30 + [0] * 30 + [1] * 240, "O": [1] * 40 + [0] * 20 + [1] * 240, "H": [1] * h + [0] * (60 - h) + [1] * 240}
        v1, _ = decide(mk(0, 0), 700, 0, True); v2, _ = decide(mk(0, 10), 700, 0, True); v3, _ = decide({k: v[:30] + [1] * 270 for k, v in mk(0, 0).items()}, 700, 0, True); v4, _ = decide(mk(0, 0), 700, 50, True); v5, _ = decide(mk(0, 0), 700, 0, False)
        v6, _ = decide({"D": [0] * 60 + [1] * 240, "S": [1] * 5 + [0] * 55 + [1] * 240, "O": [1] * 40 + [0] * 20 + [1] * 240, "H": [0] * 60 + [1] * 240}, 700, 0, True)
        ok &= (v1, v2, v3, v4, v5, v6) == ("GO", "NOGO", "HARNESS", "HARNESS", "HARNESS", "NOGO")      # S 50% / H 0 = GO; H 17% = NOGO; 30 D failures; 50/700 failed calls; incomplete; S only 8%
        print("SELFTEST CH1P", "PASS" if ok else "FAIL", v1, v2, v3, v4, v5, v6); sys.exit(0 if ok else 1)
    out = a.out; os.makedirs(out, exist_ok=True); t0 = time.time()
    vt = os.path.join(a.ctx, "verdict.txt")
    if not os.path.exists(vt): harness(out, "CH1r verdict.txt missing")
    vlines = open(vt).read().splitlines()
    if not a.allow_any_verdict and "VERDICT=GO" not in vlines: harness(out, "CH1r verdict is not GO")
    want = {l.split("=", 1)[0]: l.split("=", 1)[1] for l in vlines if l.startswith(("CONTEXTS_SHA256=", "SAMPLE_SHA256="))}
    cp, sp = os.path.join(a.ctx, "contexts.jsonl"), os.path.join(a.ctx, "sample.jsonl")
    if not (os.path.exists(cp) and os.path.exists(sp)): harness(out, "CH1r contexts/sample missing")
    if C.sha256_file(cp) != want.get("CONTEXTS_SHA256") or C.sha256_file(sp) != want.get("SAMPLE_SHA256"): harness(out, "CH1r contexts/sample hash MISMATCH vs its verdict.txt")
    sample = C.jsonl_read(sp); ctx = {r["id"]: r for r in C.jsonl_read(cp)}
    mpath = os.path.join(out, "manifest.jsonl"); man = {}
    if os.path.exists(mpath):
        for l in open(mpath):
            if l.strip(): r = json.loads(l); man[r["key"]] = r
    calls = 0; complete = True
    with open(mpath, "a") as mf:
        for q in sample:
            seen = {}
            for arm in ARMS:
                key = "%s|%s" % (arm, q["id"]); prompt = build_prompt(ctx[q["id"]][arm], q["question"]); sh = C.hashlib.sha256(prompt.encode()).hexdigest()
                if key in man: seen.setdefault(sh, key); continue
                if sh in seen: r = {"key": key, "arm": arm, "id": q["id"], "prompt_sha": sh, "reused_from": seen[sh]}
                else:
                    if a.max_calls and calls >= a.max_calls: complete = False; continue
                    resp, err = call(a.host, a.model, prompt); calls += 1
                    r = {"key": key, "arm": arm, "id": q["id"], "prompt_sha": sh, "response": resp, "error": err, "reused_from": None}
                    if calls % 25 == 0: print("calls %d (%.0fs)" % (calls, time.time() - t0), flush=True)
                seen.setdefault(sh, key); man[key] = r; mf.write(json.dumps(r, ensure_ascii=False) + "\n"); mf.flush()
    if any("%s|%s" % (arm, q["id"]) not in man for q in sample for arm in ARMS): complete = False
    real = [r for r in man.values() if r.get("reused_from") is None]; nfail = sum(1 for r in real if r.get("error")); okv = {arm: [] for arm in ARMS}
    for q in sample:
        for arm in ARMS:
            r = man.get("%s|%s" % (arm, q["id"]))
            if r is not None and r.get("reused_from"): r = man.get(r["reused_from"])
            okv[arm].append(int(bool(r) and not r.get("error") and score(q["answers"], r.get("response"))))
    v, d = decide(okv, len(real), nfail, complete)
    lostix = [i for i, q in enumerate(sample) if q["lost"]]; d["accuracy_lost_half"] = {arm: (sum(okv[arm][i] for i in lostix) / len(lostix) if lostix else None) for arm in ARMS}
    d.update({"model": a.model, "host": a.host, "options": OPTS, "reused_calls": sum(1 for r in man.values() if r.get("reused_from")), "secs_this_invocation": time.time() - t0, "ctx_dir": a.ctx, "note": "word-overlap scoring; C3 (benchmark label scheme) not tested"})
    json.dump(d, open(os.path.join(out, "summary.json"), "w"), indent=1)
    open(os.path.join(out, "verdict.txt"), "w").write("VERDICT=%s\n%s\n" % (v, d["reason"]))
    print(json.dumps(d, indent=1)); print("VERDICT=" + v); print("FINISHED"); sys.exit(2 if v == "HARNESS" else 0)


if __name__ == "__main__": main()
