# Architecture diagrams (v2.0.0)

Six diagrams in one visual language. They describe the **released configuration** (runtime `8c01879`) and show design and defaults, not measurements.

| # | Diagram | Shows |
|---|---|---|
| 1 | [System overview](arch_01_system_overview.png) | offline construction, one online turn, governed execution, and the database, with the module of each box |
| 2 | [Online sequence](arch_02_online_sequence.png) | who calls whom in one turn, the numbered steps, where the model is and is not called, and the optional reference retrieval |
| 3 | [Knowledge construction](arch_03_knowledge_construction.png) | the offline, model-free pipeline from 10,490 exposed cases to the 192-entry read-only pack |
| 4 | [Schema retrieval and the graph](arch_04_schema_retrieval_graph.png) | the retrieval stages, what the relational graph supplies to each consumer, and the switches that are off |
| 5 | [Verified reuse and fallback](arch_05_verified_reuse.png) | the six gates, the hit and miss paths, and the shared governed path (not a result cache) |
| 6 | [Versioned state and invalidation](arch_06_versioned_state.png) | the dependency chain and the table of what becomes stale on each kind of change, read from `workspace.py` |

![System overview](arch_01_system_overview.png)

The README shows a simplified overview of diagram 1 in the same colours ([light](readme/overview-light.png), [dark](readme/overview-dark.png)), drawn as SVG by `figures/architecture/readme/make_overview.py` ([light](readme/overview-light.svg) and [dark](readme/overview-dark.svg) vector sources) and rendered to PNG with cairosvg and Inter. Solid edges carry data or artifacts; dashed edges carry control. It names the same components and defaults with fewer words, and leaves out the experience references, which are off by default.

## Visual language

| Encoding | Meaning |
|---|---|
| orange | a language model reasons (model-dependent) |
| blue | deterministic code |
| green | offline construction and verification |
| grey | the analyst decides or approves |
| purple | authoritative database evidence |
| solid border | enabled in the released configuration |
| dashed border, tag **OFF** | optional or selectable, **off by default** |

Defaults shown: BM25 is the shipped ranker; verified reuse is on; experience references are off; the deterministic clause loop is off; the output contract is on. **Dense and hybrid retrieval are not drawn:** they were evaluated offline only and are not runtime components. Numbers in the boxes are constants of the implementation or counts of the shipped pack; none is a result.

## Sources and regeneration

The editable source is [`evaluation/tools/make_architecture_diagrams.py`](../../evaluation/tools/make_architecture_diagrams.py): each diagram is one function whose boxes, labels and arrows are plain data. The invalidation table of diagram 6 is read from `nl2sql/consultant/workspace.py`, so it cannot disagree with the code.

```bash
python evaluation/tools/make_architecture_diagrams.py            # writes .svg, .pdf and a 300 dpi .png per diagram, and MANIFEST.json
python evaluation/tools/make_architecture_diagrams.py --check    # renders in memory; fails on text outside its box or a changed table
```

Needs matplotlib 3.5 or later and nothing else. **matplotlib is not in `requirements.txt` or `requirements-dev.txt`** (the CI environment): install it separately, for example `pip install 'matplotlib>=3.5'`; `requirements-optional.txt` lists it with the other figure dependencies. The SVG keeps text as paths so it renders identically everywhere; the exact pixels depend on the installed sans-serif font (the font used is recorded in [MANIFEST.json](MANIFEST.json), with a SHA-256 of every file). Regeneration on the same machine is byte-identical.

## Relation to the earlier figures

`figures/final/fig_f1_architecture.png` and `fig_f2_consultation_sequence.png` (the v2.0.0 design diagrams of the release) are kept: they are referenced by the release documents and the evidence record. They do not mark which mechanisms are optional. `figures/fig0_architecture.png`, `fig0b_architecture_overview.png` and `figures/editorial/fig13_architecture_overview.png` describe the **v1.x** consultant (reviewed operators, no model-written SQL) and are historical; they remain for the v1.x articles and receipts.
