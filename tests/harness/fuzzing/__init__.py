"""Pieces of the `fuzz` test kind (docs/internal/testing_plan.md 1.1):
`mutate` (seeded inputs), `worker` (a persistent compiler process), `pool`
(driving workers), `classify` (what counts as a failure and its signature),
`minimize` (delta debugging) and `campaign` (the run itself).

Nothing here ever executes a compiled mutant."""
