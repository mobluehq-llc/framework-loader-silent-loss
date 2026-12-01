#!/usr/bin/env python3
"""Reproduce Sec. V's headline share and interval from question_outcomes_main.csv (standard library only).
Same method as ch1s.py: per-document weighted sums, cluster bootstrap over documents, 3,000 resamples, seed 20261126+21, percentile 2.5/97.5."""
import csv, random, collections, sys
SEED, B = 20261126 + 21, 3000
rows = list(csv.DictReader(open(sys.argv[1] if len(sys.argv) > 1 else "question_outcomes_main.csv")))
per = collections.defaultdict(lambda: [0.0, 0.0])
for r in rows:
    per[r["doc"]]                            # every sampled document is resampled, even if all its answers are right
    if r["ok_D"] == "0":                      # baseline wrong: denominator
        per[r["doc"]][1] += float(r["weight"])
        if r["class_if_D_wrong"] == "I": per[r["doc"]][0] += float(r["weight"])
docs = [per[k] for k in sorted(per)]; n = len(docs)
I, dw = sum(d[0] for d in docs), sum(d[1] for d in docs)
rng = random.Random(SEED); out = []
for _ in range(B):
    idx = rng.choices(range(n), k=n); a = sum(docs[i][0] for i in idx); b = sum(docs[i][1] for i in idx); out.append(a / b if b > 0 else 0.0)
out.sort()
print("documents %d  I=%.1f  baseline-wrong=%.1f  share=%.2f%%  95%% interval %.2f-%.2f%%" % (n, I, dw, 100 * I / dw, 100 * out[int(.025 * B)], 100 * out[int(.975 * B) - 1]))
