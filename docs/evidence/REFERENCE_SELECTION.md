# Reference selection: development evidence for the corrected policy

Evidence for ADR-08 and the opt-in decision of ADR-07. Everything here is **development evidence on exposed material**, produced by `python evaluation/tools/reference_selection_eval.py` (receipts `reference_selection.json` and `reference_selection_sweeps.json`). It is not independent evidence, and it was used to choose the policy, so its numbers are development estimates.

## Material and labels
- **Recipes.** Rebuilt from half of each topic's construction scenarios (even positions), tested on the other half ('covered': the topic's recipe exists, but the message was not used to build it), and again with the topic's recipe removed ('uncovered': any recipe offered is a neighbouring-topic misdirection). 245 test messages, 28 topics.
- **Paraphrases.** 20 covered-topic requests in plain analyst wording, written for this evaluation; not from any evaluation set and not generated from the recipes.
- **Playbooks.** Rebuilt on a two-fold split of topics; the relevant playbook of a first message is its primary scenario type (12 types). 490 messages.
- **Patterns.** 765 held-out Dataset A questions (not chosen as representatives); the relevant pattern is one of the question's intent.
- **Off-domain requests.** 12 modelling requests outside consumer credit, written for this evaluation. They informed the playbook and pattern floors, so they are a development control, not a test.

**Caveats.** The construction messages come from the same generator as the recipes' source messages, so covered-topic coverage is an upper bound: the independent evaluation, on independently worded requests, injected 3 of 8 covered recipes. The independent offline sweep (n = 140) used another harness and measured 36.4% neighbouring-recipe offers at floor 18 and margin 1.4 (17.9% at floor 22); ours measure 9.0% (half-split) and 1 of 20 (paraphrases) for the same setting.

## Frozen rule against corrected policy

| Metric | Frozen (`FROZEN_7249200`) | Corrected (`release_correction_v1`) |
|---|---|---|
| Recipe: own recipe offered, covered topics (coverage) | 0.886 | 0.845 |
| Recipe: abstained (withheld) | 0.114 | 0.155 |
| Recipe: other topic's recipe offered although the own exists (misdirection) | 0.0 | 0.0 |
| Recipe: precision when offered | 1.0 | 1.0 |
| Recipe: uncovered topic, any recipe offered (false-offer rate) | 0.098 | 0.09 |
| Recipe: rendered tokens per offered recipe (mean) | 414.0 | 414.6 |
| Recipe: retrieval latency P95 ms | 2.83 | 0.59 |
| Paraphrases: own recipe offered / 20 | 11 | 12 |
| Paraphrases: another topic's recipe offered | 1 | 0 |
| Paraphrases: recipe offered with the own recipe removed | 2 | 1 |
| Playbook: precision when offered | 0.687 | 0.91 |
| Playbook: coverage (right type offered / messages) | 0.682 | 0.616 |
| Playbook: abstention rate | 0.008 | 0.322 |
| Playbook: rendered tokens per correct offer (mean) | 196.6 | 195 |
| Playbook: latency P95 ms | 0.69 | 0.19 |
| Pattern: precision when offered | 0.951 | 0.969 |
| Pattern: coverage | 0.944 | 0.892 |
| Pattern: abstention rate | 0.008 | 0.08 |
| Pattern: rendered tokens per correct offer (mean) | 109.2 | 112.3 |
| Pattern: latency P95 ms | 2.27 | 0.81 |
| Off-domain: requests that received any reference / 12 | 12 | 0 |
| Off-domain: requests that received a playbook / 12 | 12 | 0 |
| Off-domain: requests that received a recipe / pattern | 0 / 1 | 0 / 0 |

Reference context consumption is bounded at 900 tokens per turn (at most one entry per kind); the figures above are per entry. Retrieval latency is well under a millisecond: the selection is not a cost.

## What was changed, and why

- **Function words are dropped from the query of recipes and playbooks.** In a 192-entry repository a few generic words ('across', 'analyze', 'predict', 'for') are rare enough to carry a playbook over a floor of 4. They help patterns (question forms such as 'What is the average ...'), so patterns keep the full query: with the filter their precision fell from 0.951 to 0.895 and coverage from 0.944 to 0.792 at the old floor.
- **Playbook floor 4 to 10.** The highest off-domain playbook score after the filter is 7.95, so 8 would sit on the edge; 10 leaves headroom and gives held-out precision 0.91.
- **Pattern floor 12 to 18.** The highest off-domain pattern score is 16.85; at 18 coverage is still 0.892 and precision 0.969.
- **Recipe floor 18 and margin 1.4 kept.** In the five-by-five sweep, with and without the filter, no setting beats them without a disproportionate rise in uncovered-topic offers; lowering the floor to 14 or 16 raises them to between 10% and 29% depending on the margin, and floor 22 (suggested by the independent report) cuts paraphrase coverage to 5 of 20.
- **Request-filler terms** ('analyze', 'predict', 'build') as an additional ignore set lowered coverage and added nothing once the floor was raised, so only function words are dropped.

## Sweeps (all settings are in the receipt)

- Playbook: 45 settings (ignore set, floor 4 to 12, minimum matched terms 1 to 3). A minimum of two or three matched terms did not improve on a raised floor at equal coverage.
- Recipe: 50 settings (ignore set, floor 12 to 22, margin 1.0 to 1.6).
- Pattern: 18 settings (ignore set, floor 6 to 24).

## The default

Selection quality improved, and nothing here or in the independent run shows that *injecting* a reference improves a consultation: the development comparison of references against none found no coverage gain and two neighbouring-recipe misdirections in eight runs, and the independent ablation found 3 of 8 covered recipes injected and no demonstrated downstream improvement. References are therefore opt-in (`KnowledgeConfig.references=False`). The policy values are fixed here and are not to be tuned on the independent confirmation results.
