# Reference verification: what each article sentence takes from each source

> **Scope.** This table records the statement-by-statement check made for the first edition of the four articles (`docs/articles/first_edition` and the V1.2.1 release tag (`v1.2.1-research-prototype`) `v1.2.1-research-prototype`). The revised articles of 2026-12-23 cite the same reference set (R-numbers) and give the depth to which each reference was read in their own reference lists; a statement-by-statement table for the revised wording, and for the references R4 and R5 that the revised Article 1 cites, has not been produced.

Date 2026-12-23. Every sentence in the four articles that cites a source was checked against that source, against the cited page (and, where the sentence needed more than an abstract, the body). **Abstract-only sources support only what an abstract states**: existence, purpose, stated contributions. None of the articles uses an abstract-only source for an evaluation result, a limitation, or a conclusion that would require the full text. Where a first draft overstated a source, the sentence was corrected; those corrections are recorded below. Page content was treated as untrusted data and paraphrased.

| reference | used in | statement as now worded | supported by | depth read |
|---|---|---|---|---|
| R1 | A1 s3 | describes an intent step; table and column selection by retrieval and model calls; an evaluation procedure that includes a human-in-the-loop flow | body: 'Intent Agent', 'Table Agent', 'Column Prune Agent', 'Evaluation Procedure' (the post does not describe human review of generated queries, and the article does not say it does) | full page |
| R2 | A1 s3 | describes an internal chatbot for self-serve data insights built from a knowledge graph, a Text-to-SQL agent and an interactive interface; reports over 300 weekly users | abstract (the article uses nothing beyond the abstract; the 53% internal-benchmark figure is not used) | abstract only |
| R3-R5 | A1 s3 | Spider, BIRD and Spider 2.0 are Text-to-SQL benchmarks (the formulation the benchmarks use is a question to a query) | abstract pages | abstract only; evaluation sizes are not used in the articles |
| R6, R7 | A1 s3 | a substantial literature on prompting and decomposition for Text-to-SQL exists (DIN-SQL; a benchmark evaluation of LLM prompting) | titles and abstracts | abstract only; no result is quoted |
| R8 | A1 s3; A4 s3, s7 | CoSQL is a corpus of database dialogues between a user and an SQL expert with tasks that include SQL-grounded dialogue-state tracking | abstract (the earlier wording 'questions that refine each other' was PARTLY supported and was removed) | abstract only |
| R11 | A1 s3 | Data Interpreter plans and executes multi-step data-science workflows | abstract | abstract only |
| R13 | A2 s3 | execution-guided decoding conditions generation on the execution of partially generated programs | abstract; and body (Execution-Guided Decoding): partial programs with execution errors or empty outputs are dropped from the beam | abstract and one body section |
| R16 | A1 s3; A2 s3 | a metrics layer defines measures once (versioned YAML) and MetricFlow generates SQL from those definitions | body: 'MetricFlow', 'Use case' (the phrase 'at query time' was inferred, not stated, and is not used) | full page |
| R17 | A1 s3; A4 s3, s4, s7 | users edit a step-by-step explanation of a generated query to fix errors | abstract and body sections 1 and 3 (the earlier wording 'without reading the SQL' was NOT supported and was removed) | abstract plus body sections |
| R18 | A4 s3, s7 | AmbiQT benchmarks questions that each admit two plausible SQL interpretations; LogicalBeam is a decoding algorithm aimed at returning all valid interpretations among its top candidates | abstract (the earlier wording 'several candidate queries' was loosened to the abstract's) | abstract only |
| R19 | A1 s3; A4 s3, s7 | limit what an LLM component may call or do; require human approval for high-impact actions | body: 'Prevention and Mitigation Strategies', items 1, 4 and 6 | full page |
| R20 | A1 s3; A4 s3 | agentic systems often trade latency and cost for task performance; autonomy brings higher cost and the potential for compounding errors; recommends the simplest solution that works | body: 'Agents', 'When (and when not) to use agents' | full page |
| R21 | A1 s3; A4 s3 | multi-agent systems use substantially more tokens than chat (about 4x for agents and about 15x for multi-agent systems, as the post states); economically viable only where the task value is high enough | body: 'Benefits of a multi-agent system' | full page |
| R22 | A3 s3 | Orca introduced iteration-level scheduling and selective batching | abstract (USENIX page; PDF not read) | abstract only |
| R23 | A3 s3 | PagedAttention is an attention algorithm inspired by virtual memory and paging, aimed at KV-cache memory wasted by fragmentation and duplication | abstract | abstract only |
| R24 | A3 s3 | Sarathi-Serve uses chunked-prefills and stall-free scheduling to address a throughput-latency tradeoff | abstract | abstract only |
| R25 | A3 s3 | DistServe assigns prefill and decoding to different GPUs; goodput is in the title; the abstract speaks of the maximum rate served within both latency constraints | abstract (the earlier wording that the abstract DEFINES goodput was PARTLY supported and was corrected) | abstract only |
| R26 | A3 s3 | temporary high-latency episodes, unimportant in moderate-size systems, can come to dominate overall service performance at large scale | abstract as shown on the page (the earlier 'rare' and 'variability of components' wording was not in the abstract and was removed) | abstract only |
| R27 | A3 s3 | requests wait in a waiting queue and decode requests in a running queue are prioritized; KV cache is managed in blocks (16 tokens by default); continuous batching | body sections 'LLM Engine & Engine Core', 'Scheduler', 'Generate function', all in the verbatim part of the page | about 40 K of ~63 K characters read verbatim; only statements found there are used |
| R28 | A1 (revised 2026-12-25) | a production description of a text-to-SQL assistant adds curated table metadata and personalised retrieval ahead of generation, and builds a benchmark tailored to the application with periodic expert review | body: introduction, 'Strategy #1', 'Strategy #5: Ongoing Benchmarking' (read through a fetch tool on 2026-12-25; no figures or numbers from the page are used) | full page |

## Corrections made after verification

1. R1: 'human-in-the-loop evaluation of generated queries' was PARTLY supported; the post describes a human-in-the-loop *flow* in its evaluation procedure. Reworded.
2. R1, R2: 'the dominant formulation in enterprise deployments' was an unsupported generalization; reworded to 'the formulation used by the benchmarks and by the systems Uber and LinkedIn describe'.
3. R8: 'dialogue as a sequence of questions that refine each other' was PARTLY supported; reworded to the abstract's description.
4. R17: 'correct generated SQL without reading it' was NOT supported (the paper says users can find and fix errors with the explanation and the result, even if unfamiliar with SQL, and the article makes no such claim now).
5. R18: 'proposes several candidate queries' loosened to the abstract's statement of AmbiQT and LogicalBeam.
6. R25: the abstract does not define goodput; reworded.
7. R26: the abstract says 'temporary high latency episodes', not 'rare spikes'; reworded.

## What was not verified

- Evaluation sizes and limitations of R2-R7, R9-R15, R18, R22-R26 beyond their abstracts. The related-work report states these as 'as stated on the page read'; the articles do not rely on them.
- The Pinterest engineering post (HTTP 403) and a LinkedIn engineering blog post (not located) were not read and are not cited.
- Nothing in the articles claims that an unread part of any source agrees with its abstract.
