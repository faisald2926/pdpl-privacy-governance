# Evaluation scenarios

Synthetic, hand-written cases for the rule-driven Risk module. All companies, activities and people are
fictional; no real personal data. Each file is one test case with its **expected** outcome, written by
reasoning from the cited rules (the reasoning is in `notes` / `description_*`), then checked against the
reference engine in `data/legal/tools/`. The backend module runs them as automated tests too: it is
correct for these cases when it produces the same outcomes.

| Folder | Cases | Schema | Reference engine | Acceptance scenarios covered |
|---|---|---|---|---|
| `risk/` | 30 | `data/legal/schemas/scenario-risk.schema.json` | `risk_engine.py` | R1 `RK-004` (data becomes more sensitive), R2 `RK-005` (missing information), R3 `RK-006` (new safeguard) |

File names start with the scenario id (`RK-###`). The `acceptance_case` field (`R1`-`R3`) marks the cases
behind Athar's Risk acceptance scenarios.

## Risk (`risk/RK-*.json`)

* `facts` - one processing activity per `data/legal/risk-facts.schema.json`; `mitigations` - `[{id, evidenced}]`.
* `expected_status` (`complete` / `blocked_missing_information`), `expected_missing_fields`,
  `expected_dpia_required`, `expected_dpia_triggers` (rule ids in `risk-rules.yaml`),
  `expected_severity`, `expected_likelihood`, `expected_inherent_level`, `expected_residual_level`,
  `expected_applied_mitigations`, `expected_priority`.
* Change cases add `previous_facts` / `previous_mitigations` with the previous levels and
  `expected_change` (`raised` / `lowered` / `unchanged`, comparing residual levels).

## Running

```
uv run --project data/legal pytest data/legal          # engine vs. every scenario + safe-side properties
uv run --project data/legal python data/legal/tools/verify.py   # schemas and cross-references
```

Besides exact expectations, the tests check safe-side properties over all cases: deleting any required
risk fact never lowers the inherent risk level (it blocks the final assessment instead), an unevidenced
safeguard changes nothing, and more sensitive data never lowers the risk.
