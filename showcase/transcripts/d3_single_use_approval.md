# D3: an approval is single-use, even with three simultaneous clicks

SCRIPTED fixture.

Three threads approved the same run at the same instant. Outcomes: `['published', 'replayed', 'replayed']`.

Published deliveries: 1 (expected 1). The other two approvers were told the approval was already used and nothing was re-run:

> That approval was already used (the query ran once). Nothing was run again and nothing changed.
> That approval was already used (the query ran once). Nothing was run again and nothing changed.
