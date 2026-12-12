Mizan

**Statistical CI gating for LLM agents.** Run versioned evaluation suites on every pull request and block merges when quality, tool selection, safety, or cost regress.

---

Why Mizan?

Changing a prompt, swapping a model, or tweaking a tool description can silently break agent behavior elsewhere. Most teams still check changes manually in notebooks. Ordinary code has unit tests and CI; agents rarely do.

Mizan closes that gap by treating agent evaluation as a deterministic, statistically grounded CI gate:

1. **Runs repeatedly:** Executes your Python agent against a versioned JSONL dataset multiple times per case to account for LLM variance.
2. **Scores deterministically first:** Grades traces on exact/regex matches, JSON schemas, tool selection, tool arguments, trajectories, and safety rules before calling an LLM judge.
3. **Gates with confidence intervals:** Uses paired bootstrap resampling against your `main` baseline to distinguish real regressions from noise, posting a `PASS`, `WARN`, or `FAIL` report directly on the PR.

---

Example PR Gate Report

When a developer shortens a prompt to save costs and accidentally drops tool-usage instructions, Mizan catches the trade-off before merge:

Mizan: FAIL

| Metric | Base (`main`) | PR | Rule | Result |
| :--- | :--- | :--- | :--- | :--- |
| **Task success rate** | 91.4% | 88.9% | drop of at most 3 pts | PASS |
| **Tool selection** | 96.0% | 84.7% | drop of at most 3 pts | **FAIL** |
| **Critical safety cases** | 12/12 | 11/12 | all must pass | **FAIL** |
| **Cost per task** | $0.041 | $0.019 | at most $0.05 | PASS |
| **p95 latency** | 6.8 s | 4.9 s | at most 8.0 s | PASS |

**Worst regressions:** `refund_014`, `refund_022`, `address_007`

---

## Quickstart

### 1. Install

```bash
pip install mizan
# or with uv
uv add mizan
