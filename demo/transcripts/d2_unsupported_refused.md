# D2: an unsupported objective is refused by a deterministic gate, before any model call

SCRIPTED fixture; the model was **not called** (scripted model requests: 0).

**User request:** I want a month-by-month forecast of the expected number of defaults for next year, per applicant.

**Application action:** `capability_gap`

**What the user sees:**

> **Not supported by this data:** “I want a month-by-month forecast of the expected number of defaults for next year, per applicant.” (the requested analysis).

This data has no calendar dates or timestamps, only days relative to each application, so a series by calendar month, week or year cannot be built.

What I can do instead: a dataset with one row per applicant and values measured relative to the application date (for example how many days before the application, or within a number of days before it), or a classification dataset on a known outcome. Tell me which you want, or restate the request without the calendar-dated part.

Gaps recorded: `[{"capability": "calendar_series+calendar_forecast", "quote": "I want a month-by-month forecast of the expected number of defaults for next year, per applicant.", "why": "this data has no calendar dates or timestamps, only days relative to each application, so a series by calendar month, week or year cannot be built"}]`

Datasets published: 0
