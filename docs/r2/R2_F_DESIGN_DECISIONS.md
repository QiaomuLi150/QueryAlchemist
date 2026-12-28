# R2-F design decisions

## Routing

| Option | Assessment | Decision |
|---|---|---|
| A. Keep the current routing | keeps instructions that contradict the wanted behaviour; no way to detect a mismatch | rejected |
| B. Better instructions only | addresses the cause, but a contradictory decision would still pass unnoticed | used, not sufficient alone |
| C. Typed delivery field in the same decision | states the needed output separately from the action; one short field, no added call | **selected**, with B |
| D. Deterministic dispatch from the request's words | a word list would misread "how many rows are in the dataset?" and would encode phrasings | rejected as a word rule; kept as a consistency check on C |

**Selected.** The decision has a new first field, `delivery`:

| Value | Meaning | Path |
|---|---|---|
| `dataset` | a table of records, one row per entity or event | specification |
| `answer` | a value, aggregate, breakdown, ranking or one record's details | lookup |
| `none` | advice, explanation, exploration, a data check | reply, ask, recommend, profile |

It comes first so that the model settles the output before it picks the action. The instructions judge by content, not by verb or by mention of modelling. An unclear choice between records and a summary is a reason to ask.

**Consistency check in code.** `lookup` with `delivery = dataset` contradicts itself. The decision is sent back once per turn, and only if the turn can still pay for the correction and a statement. A matching verified template is offered first, so reuse keeps its single call. A second `lookup` is carried out and labelled as a one-off result with no agreed columns or key.

The opposite contradiction (`specify` with `answer`) is not overridden, because discarding a written specification on the strength of one field is the riskier error.

How each kind of request is separated:

| Request | Handling |
|---|---|
| Scalar lookup, breakdown, ranking | `answer`, lookup, two calls as before |
| Tabular extraction, with or without the word "dataset" | `dataset`, specification |
| Explicit dataset or export | same; a lookup is corrected or plainly labelled |
| Exploratory consultation | `none`; no statement |
| Governed profiling | `none`, `profile`, unchanged |
| Ambiguous | `ask` |

## Contract

| Issue | Alternatives | Decision |
|---|---|---|
| Absent target | instruct only; require a source column; recognise a stated absence | instruct, and recognise a narrow set of phrases about the target itself. A named source always wins. Unrecognised text stays a target, as before |
| Row order | instruct the model; sort after execution; add the order to the statement | add `ORDER BY` the grain key before the checks and the approval, so the analyst approves what runs. Skipped when the statement orders or limits its rows, or its key cannot be read |
| Column names | force reference-style names | rejected: the requests gave none |

The order change makes the historical relaxed tier pass on statements like J9. That is a side effect, not an accuracy gain, so the proposed evaluation compares rows without regard to order in **both** arms.

## Not done

* No rule for "List …" or any other wording, and no table-specific rule.
* No value-level SQL check for the Q03-1 type of error.
* No extra model call for routing.

## Possible v2.1.0 work: adaptive execution

| Pathway | When | Saving to look for |
|---|---|---|
| Verified executable reuse | whole-request match, checked before the first decision | the decision call |
| Lightweight governed extraction | single table, named columns, simple filter | most of the specification text, which could be derived by code |
| Tool-equipped consultation | exploratory work that needs data checks | fewer specification turns |
| Full structured workflow | joins, targets, time windows, revisions | none; this is where it earns its cost |
| Clarification or abstention | a material choice is open, or data are missing | a wrong dataset |

The second row matters most after this change, because simple tables now take the longer path.
