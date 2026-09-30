# DGLS provenance

This directory contains an independent clean-room implementation of Distributed
Guided Local Search (DGLS), based on Yanchen Deng, Xinrun Wang, and Bo An,
“GDBA Revisited: Unleashing the Power of Guided Local Search for Distributed
Constraint Optimization,” AAAI 2026, DOI `10.1609/aaai.v40i35.40179`.

The public behavioural reference is
`https://github.com/ycdeng-ntu/DGLS`, inspected at commit
`0c4bc46f715d735e1b52f48538ae45220e515938` (accessed 2026-09-27).  No explicit reuse licence was found
in that repository.  Its source is not copied, imported, or vendored here.

The implementation reuses only PACT’s already-validated pairwise factorization
API.  Binary factors use the published multiplicative modifier semantics; unary
modifier support follows the public implementation’s documented extension and is
tested independently.  Modifiers affect search guidance only.  Reported costs are
always recomputed using the canonical PACT evaluator from the best original-cost
allocation.
