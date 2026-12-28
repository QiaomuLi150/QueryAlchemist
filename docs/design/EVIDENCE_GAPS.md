# Unresolved evidence gaps

What is not known, and what would close each gap. Nothing here is hidden elsewhere; each row says whether anything was run.

| Gap | Status | What would close it |
|---|---|---|
| **2.0.1 has not been independently evaluated for accuracy.** Its live checks are development qualification on small sets; the measurements in the evidence matrix describe v2.0.0 or the first candidate and are not transferred. | open | an independent campaign on 2.0.1 |
| **The release build itself was not run with a model.** The live runs used `2.0.1.dev0`; the runtime differs only in the version string, which a test checks by hash. | accepted by the independent reviewer | a live run of the release build |
| **Three behaviours of the final code have only offline tests:** the correction of a contradictory delivery decision (it never triggered live), refusing reuse for a different question, and refusing an old approval after a revision. The last two passed live before the routing fix. | open, not blocking for the reviewer | a targeted live run |
| **Eleven checks that need restricted evaluation assets cannot run in a public clone** (the independent template verification, evaluation-asset hashes, the end-to-end bundle, the acceptance-catalogue generator). They are reported `NOT_VERIFIED`, never as passed; a synthetic multi-query verification covers the output contract in their place and does not replace them. | open by design | the restricted assets, held by the maintainer |
| **One model, one database, one platform.** Qwen3.8-27B on vLLM; the shipped synthetic database; Ubuntu x86_64. | open | measurements on other models, databases and platforms; each is separate work |
| **No dedicated-hardware timings.** Every duration was taken on shared, loaded hosts. | open | a run on a quiet machine |
| **Concurrency with a real model** is unmeasured; two sessions were shown not to cross. | open | a bounded concurrent live run |
| **Natural recurrence of requests** (what share of real requests equals a verified template) is unknown. | open | a log of real requests |
| **Money cost** was never computed. | open | a price for the endpoint |
| **No numeric non-functional targets exist** (see [non-functional requirements](NONFUNCTIONAL_REQUIREMENTS.md)). | open | the owner sets them |
| **The static gate does not refuse a star projection**; the result check decides afterwards (an independent review expected a refusal). | recorded behaviour of the checker, unchanged | a design decision, not a defect fix |
| **Root-user and container behaviour.** PostgreSQL refuses to run as root; a test run as root now stops at once with an actionable message (`tests/conftest.py`), and the `Dockerfile` runs as a non-root user. The application started as root still ends in PostgreSQL's own `initdb` error; the runtime was left unchanged so that it keeps the 2.0.1 release hash. CI builds the image and runs the quick suite and the served-process smoke test in it. | closed for the offline suite and the scripted application | a live model run inside the container |
| **Real users** have not used it. | open | a user study |
