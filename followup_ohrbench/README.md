# Follow-up measurements (Sec. V of the note, release v1.2)
PDF only, on a subset of OHR-Bench (Zhang et al., ICCV 2025, arXiv:2412.02592; CC BY 4.0, not redistributed here). This is separate from the six framework defaults tested in Secs. II-IV; it uses PDF libraries called directly.
- `PLAN_CH1S.md`, `PLAN_CH0T.md`: the plans, committed to the author's repository before the runs (no third-party registry). Release copies with host names and private paths generalised; otherwise verbatim.
- `ch1s.py`, `ch1p.py`, `ch1_common.py`, `ch1s_prep.py`, `ch_stage0.py`, `ch_stage0b.py`, `ch0t.py`: the frozen runners, shipped verbatim so their hashes match the plans (comments may mention host nicknames and private paths of the original setup). They need OHR-Bench and a local model server to re-run.
- `results/`: summary, verdict, per-question outcomes, manifests and `reproduce_sec5.py` (see `results/MANIFEST_README.md`). `results_repeat/`: summary of the repeat. `results_stage0b_0t/`: summaries of the coverage-criterion and table-row runs. `RESULTS_*.md`: the written results (release copies).
- Not shipped: the OHR-Bench question file, the derivation script for the per-question CSVs, and the embedding-limit token counts that appear in no part of the note.
- Verify the headline: `cd results && python3 reproduce_sec5.py question_outcomes_main.csv`.
