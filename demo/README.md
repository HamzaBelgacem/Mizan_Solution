# Demo data

`runs/*.json` are recorded runs of the event-concierge demo agent (80 cases x 3 repeats each):
the healthy baseline and three regressions. The read-only demo (`app.py`, `src/mizan/demo.py`)
loads them into a scratch database on start-up.

Re-record them after changing the demo agent or dataset:

```bash
cd examples/event_concierge
mizan run --save-baseline --label main -p variant=baseline
mizan run -p variant=short_prompt --label "PR: short_prompt"
mizan run -p variant=cheap_model --label "PR: cheap_model"
mizan run -p variant=loose_tool_desc --label "PR: loose_tool_desc"
mizan runs                                   # copy the run ids
mizan export <run-id> -o ../../demo/runs/01_main.json    # and so on, one file per run
```

Try the demo locally: `pip install uvicorn` (already a dependency) then `uvicorn app:app`
from the repository root, or `mizan serve --read-only` for the normal store without actions.
