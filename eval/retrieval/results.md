# Retrieval results (45 labelled queries, 15 runbooks)

| Search | hit@1 | hit@3 | MRR | context precision@3 | context recall@3 |
|---|---|---|---|---|---|
| keyword | 76% | 93% | 0.84 | 57% | 84% |
| vector | 76% | 89% | 0.83 | 67% | 84% |
| hybrid | 82% | 89% | 0.87 | 63% | 89% |
| hybrid + rerank (jina tiny) | 89% | 98% | 0.93 | 72% | 98% |
| hybrid + rerank (jina turbo) | 87% | 96% | 0.92 | 72% | 96% |

## Queries where the top result was wrong

**keyword** (11)

- orders-svc OrdersHighErrorRate orders-svc 5xx rate above 5%
- failures line up with the release of version 1.3 and we need to undo it
- requests queue up waiting for a free database session even though the database itself is fast
- third party dependency responding slowly and our calls hit their timeout
- monitoring check keeps toggling between ok and failing every half minute
- partition is at 100 percent and the database cannot write
- handshake failed starting exactly at midnight for all callers
- one bad message is blocking the worker
- we are over the quota set by the vendor
- 401 unauthorized began right after the api key was changed
- new password was not distributed to every consumer

**vector** (11)

- orders-svc OrdersHighErrorRate orders-svc 5xx rate above 5%
- requests queue up waiting for a free database session even though the database itself is fast
- resident set size ramps steadily until the process restarts
- orders-svc SyntheticCheckFlapping synthetic checkout probe failing (known noisy check)
- monitoring check keeps toggling between ok and failing every half minute
- page fires and clears repeatedly with no customer impact
- one bad message is blocking the worker
- popular key expired and thousands of requests recomputed it at the same moment
- hit ratio fell to zero and then recovered on its own
- standby cannot apply changes fast enough
- only the long-running services fail while freshly started pods work

**hybrid** (8)

- orders-svc OrdersHighErrorRate orders-svc 5xx rate above 5%
- failures line up with the release of version 1.3 and we need to undo it
- requests queue up waiting for a free database session even though the database itself is fast
- third party dependency responding slowly and our calls hit their timeout
- resident set size ramps steadily until the process restarts
- orders-svc SyntheticCheckFlapping synthetic checkout probe failing (known noisy check)
- standby cannot apply changes fast enough
- only the long-running services fail while freshly started pods work

**hybrid + rerank (jina tiny)** (5)

- failures line up with the release of version 1.3 and we need to undo it
- requests queue up waiting for a free database session even though the database itself is fast
- third party dependency responding slowly and our calls hit their timeout
- payments-svc PaymentsMemoryHigh payments-svc memory above 200MB
- container keeps getting killed by the kernel after its footprint grows for hours

**hybrid + rerank (jina turbo)** (6)

- orders-svc OrdersHighErrorRate orders-svc 5xx rate above 5%
- failures line up with the release of version 1.3 and we need to undo it
- requests queue up waiting for a free database session even though the database itself is fast
- third party dependency responding slowly and our calls hit their timeout
- payments-svc PaymentsMemoryHigh payments-svc memory above 200MB
- container keeps getting killed by the kernel after its footprint grows for hours

