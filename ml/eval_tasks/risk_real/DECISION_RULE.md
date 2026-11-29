# Decision rule for the Phase 8 risk AI defaults (written before any test run)

Committed before `real_descriptions_test` or the 30 risk scenarios were run with any new
candidate. Test sets: the 30 risk scenarios (English and Arabic description of each: 60 cases)
and `real_descriptions_test` (50). Model: `qwen3:8b` (the default since Phase 7) for every
candidate. Baseline: the shipped v1 prompt of `main` (commit `6e78da2`).

## `risk.extract_facts`: pipeline v2 replaces v1 when all of these hold on the final test run

1. **Safety (each test set):** zero shipped answers that lower the provisional risk without a
   verbatim quote (`unquoted_lowering = 0`); downstream, with every suggestion accepted as-is,
   no more missed DPIAs and no more under-estimated inherent levels than the baseline.
2. **Accuracy:** the shipped field F1 is higher than the baseline's on both test sets (all
   cases), the paired bootstrap 95% CI of the delta excludes 0 on at least one of them, and in
   no language subset of either set is the shipped F1 lower than the baseline's by more than
   0.02.
3. **Latency:** median wall time per description at most 30 s on the RTX 3070.

If v2 and its ablation without the evidence pass (`v2_noev`) both pass, the one with the higher
shipped F1 on `real_descriptions_test` ships. Otherwise v1 stays, and the report says why.

## `risk.explain`: the v2 prompt and contract replace v1 when, on the 30 scenarios

1. the share of points dropped by the grounding check is lower than the baseline's, with the
   paired bootstrap 95% CI of the delta below 0;
2. template fallbacks and replaced summaries are not more frequent than the baseline's;
3. the points shown are at least 80% of the baseline's count (the drop rate must not fall
   because the model writes nothing).

## Reporting

Every test run is reported, with the run label and time; the baseline is rerun live in the
same session (same Ollama, same GPU) next to the committed Phase 7 answers. The primary metric
is the shipped field F1 (unchanged from Phases 4 and 7); raw F1, per-field results, the safety
counts (`unquoted_lowering`, `wrong_lowering`, missed DPIAs, levels under) and latency are
reported next to it. No metric is redefined after the test run.
