# Routing evidence — stage 4

**Status: the mechanism is built; the measurement has not run yet.** The gate for
stage 4 is a written result with numbers, and the numbers need a live model —
`forge-agent` with a browser — which the machine that built this could not reach.

## The question

The moderator picks who speaks from the role catalog. Does that routing add
anything a fixed panel would have missed? The audit of the retired council said
this could not be answered; stage 4 is the answer attempt.

## What is built

| Piece | Where |
|---|---|
| `loop.routing: dynamic \| fixed` and `loop.fixed_panel` | `config/council.yaml`, `src/mantrana/config.py` |
| the fixed-panel branch in the loop | `src/mantrana/orchestrator.py` (`routing == "fixed"`: the panel speaks every round in order, the moderator is called once, to synthesise) |
| the evaluation set — 20 real problems | `evals/routing_problems.yaml` |
| the run and the score | `scripts/routing_eval.py` |

`routing: fixed` with an empty or unknown `fixed_panel` is a config error, so the
control arm cannot be misconfigured silently.

## The metric

One number per problem: **did a role the moderator routed to — a role the fixed
panel would never have invited — add a claim the panel would have missed?**

- A *claim* is a ledger line (recommendation, risk, critique, improvement) from a
  role's structured reply.
- It is *distinct* when its content words overlap every fixed-panel claim's by
  less than 0.4 (Jaccard, words of four letters or more, common words dropped).
- A problem scores 1 when at least one distinct claim came from a role outside
  the panel.

The metric is lexical: a claim that paraphrases the panel counts as distinct.
That is the price of scoring 20 problems without a second model to judge them.

## The dry run — a mechanism check, not evidence

`python scripts/routing_eval.py` runs the harness with the fake clients. It
prints and writes `evals/routing-result-dryrun.json`:

```
20 problems, panel ARCHITECT, CRITIC, SME — dry-run (fake clients — not evidence)
total: 1/20 problems had a distinct claim from a routed role
       the moderator routed outside the panel in 1/20
```

The one scored problem is `private-banking-exit`: the invariant rule forces
COMPLIANCE when the problem mentions a bank, so the dynamic run adds a role the
panel does not have — and the fake script gives every role different canned
lines, so its claims look distinct. **This is an artefact of the fake script and
the invariants, not a finding.** It proves the harness runs end to end and the
two modes differ; it says nothing about routing quality.

## The real run

On a machine with `forge-agent` on `PATH` (a browser window per role):

```bash
python scripts/routing_eval.py --live --out evals/routing-result.json
```

It costs 20 problems × 2 runs. Each run is a full council: with
`max_rounds: 3` and five roles that is up to ~20 model turns per run — budget
for it before starting, and pass `--limit 3` first to see the shape.

## The decision gate (set before the numbers arrive)

- **Dynamic stays the default** if a routed role adds a distinct claim in at
  least 5 of the 20 problems (25 %).
- **Otherwise fixed becomes the default** and dynamic the opt-in
  (`loop.routing: dynamic`), because the routing then buys less than it costs in
  moderator turns.

The result goes in this file, dated, with the JSON beside it.
