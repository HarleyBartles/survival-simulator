# Repository documentation

`docs/` describes product behavior, domain design, accepted architecture and evidence that remains useful to understand those decisions. It should not carry the live delivery queue, assignment state or agent procedures.

- [`decisions/`](decisions) contains one durable architecture decision per ADR. [`decisions/README.md`](decisions/README.md) is the index and template. Keep accepted, proposed and superseded status explicit; do not merge unrelated decisions merely to reduce file count.
- [`v2/simulation-invariants.md`](v2/simulation-invariants.md) is the governing behavior contract for the v2 simulation. Add concise cross-cutting design steers there; keep detailed domain contracts in their relevant documents and ADRs.
- [`v3/first-hotel-invariants.md`](v3/first-hotel-invariants.md) records the active first-hotel behavior and recovery contracts for the v3 rebuild.
- [`api/openapi.yaml`](api/openapi.yaml) is the maintained OpenAPI 3.1 request/response contract for the current Django JSON API. CI validates the document and checks representative responses and route coverage against it.
- Other [`v2/`](v2) documents describe simulation concepts and domain designs such as needs, knowledge, movement, accommodation, meal service and activity selection. Keep a standalone document when it defines a coherent domain contract or provides product-facing rationale.

The operational v2 sequence and implementation/evidence status are agent documents: [roadmap](../.agents/roadmaps/version-two/roadmap.md) and [feature map](../.agents/roadmaps/version-two/feature-map.md). Agent procedures, JIT plans, audits and experiments belong under [`.agents/`](../.agents/README.md).
