# Decision records

Short records of decisions that shape the format or the project. Each says what was decided, why, and what follows from it.
Records are not edited once accepted; a later record supersedes an earlier one.

| No. | Decision | Status |
|---|---|---|
| [0001](0001-record-decisions.md) | Record decisions | Accepted |
| [0002](0002-independent-blocks.md) | Price levels are stored in independent ten-minute blocks | Accepted |
| [0003](0003-read-back-every-write.md) | Every write is read back and compared before it is kept | Accepted |
| [0004](0004-recency-rank-references.md) | Order events name their order by recency rank, not by id | Accepted |
| [0005](0005-name-and-extension.md) | The project is called lobpack and files end in `.lobpack` | Superseded by 0010 |
| [0006](0006-snapshot-layout.md) | Sampled books get their own layout, stored as changes between snapshots where that is smaller | Accepted |
| [0007](0007-runtime-cpu-dispatch.md) | Wheels carry a baseline and an x86-64-v3 build and the processor picks one at import | Accepted |
| [0008](0008-paged-per-order-streams.md) | Per-order files can carry a seek table and replay checkpoints for random access | Accepted; how checkpoints are stored superseded by 0009 |
| [0009](0009-chained-delta-checkpoints.md) | Replay checkpoints are stored as a chain of deltas | Accepted |
| [0010](0010-carnet.md) | The project is called Carnet and files end in `.carnet` | Accepted |
