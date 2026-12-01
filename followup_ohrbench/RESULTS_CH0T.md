> Release copy. Otherwise verbatim: the original header, host names and private paths are generalised (machine A = main-run host, machine B = repeat host). Any hash registered in the text refers to the unedited file.

# CH0t RESULTS: table binding loss that a bag of tokens cannot see (run 2026-11-26 on machine A)
Plan: `PLAN_CH0T.md` (Amendment 7 to `../PLAN.md`). **Label: CONFIRMATORY** for B1; the added-loss-points line EXPLORATORY. NOT blind: the 25-document smoke summary was seen before the plan froze (plan says so).

## Verification
machine A `~/…`: `sha256sum -c SHA_FROZEN.txt` and `ch0t.py` 02c4e943... = PLAN, ch_stage0.py 6b688e22..., ch_stage0b.py b16c9b5a... = PLAN (re-hashed after the run, all equal). Data: OHR-Bench `qas_v2.json` sha256 2446db28...; 1,444 scorable table questions in text-layer files, 1,018 with bindable rows, 36 binding-unscorable on the ground-truth text (3.5%, limit 10%: H0t passed). Planted-control gate and `gt_as_loader` control passed (0 of 982 eligible questions lost binding when the loader is the ground-truth text). 684.8 s, FINISHED, 0 unmeasured except pypdf 7 and PyPDF2 1 questions. Copies: `results/verdict.txt`, `ch0t_summary.json`, `ch0t_run.log` (row file on machine A).

## Verdict (first line): `VERDICT=MET` (B1 met for 6 of 6 loaders; 0 not measured)
B1: at least 5% of eligible files with a binding-lost question and Clopper-Pearson lower limit above 2%. Per loader (files with at least one eligible question):
| Loader | files with binding loss | share (CP95) | questions lost / eligible | added loss points on all table questions |
|---|---|---|---|---|
| pdfminer (pages) | 115 / 160 | 0.719 [0.642, 0.787] | 396 / 782 (50.6%) | 27.4 |
| pdfminer (high) | 120 / 170 | 0.706 [0.631, 0.773] | 403 / 807 (49.9%) | 27.9 |
| PyPDF2 | 39 / 163 | 0.239 [0.176, 0.312] | 80 / 768 (10.4%) | 5.5 |
| pypdfium2 | 41 / 172 | 0.238 [0.177, 0.309] | 84 / 825 (10.2%) | 5.8 |
| pypdf | 37 / 169 | 0.219 [0.159, 0.289] | 70 / 811 (8.6%) | 4.8 |
| pdfplumber (lean) | 30 / 165 | 0.182 [0.126, 0.249] | 56 / 785 (7.1%) | 3.9 |
Predictions: MET 90% (yes); MET for at least 3 loaders 55% (yes, 6); pdfminer file share 40% or more (yes, 71-72%).

## Reading (EXPLORATORY) and kill lines
Stage 0b's table figures (16-20% of table questions lost) are lower bounds: on top of them, 4 to 6 points of table questions (28 points for pdfminer) lose row binding while the bag rule says "kept". Caveat from the plan: pdfminer's layout analysis can re-order cells into a different but correct reading order, which the row rule would call lost, so the pdfminer rows are upper-leaning; the five other loaders (4 to 6 points added) are not affected by that caveat to the same degree. The window rule under-counts small tables.
## Decision it changes
Report the stage-0b table figures together with this second loss; stage 1's surgical-repair arm cannot repair binding, so a layout-preserving arm is needed for table questions before stage 1's GPU-days are spent. Not claimed: that binding loss changes a model's answer.
