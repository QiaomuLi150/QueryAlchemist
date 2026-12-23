# Resource budget and cleanup rule (set before E-P2 / E-P3-A execution, 2026-12-22)

| resource | budget | basis |
|---|---|---|
| scratch location | `/tmp/qa_ep` on the local disk `/dev/md0` (643 GB free at start); NOT the network home (95% full). `/tmp/qa_ep` rather than the session scratch folder because the embedded PostgreSQL's unix-socket path must stay under 107 characters | owner decision D-07 |
| scratch disk | at most 40 GB at any time; expected peak under 8 GB (one tier database at a time; the 10 M-row database is about 2.5 GB); each tier database is deleted after its tier | measured: 1 M rows = 226 MB |
| CPU | at most 30 cores: the 30 least busy cores at start (own `/proc/stat` sampling, `receipts/cores.txt`), enforced with `taskset` for the whole process tree (harness, children, PostgreSQL, workers); runs are sequential | owner decision D-07 |
| memory | builder peak (generated frames held for the independent oracle) expected under 40 GB; runs under 4 GB | host has about 1.4 TB free |
| time | E-P2 about 2 h; E-P3-A about 2 h; stop rules per run (child timeout 1,500 s) | |
| network, GPU, provider, embeddings | none | owner boundary |
| cleanup | delete only what this stage created: `/tmp/qa_ep/*` (databases, spec files after copying, debug files) and the `ep2-*` child temp dirs inside it. Nothing else is removed | |
