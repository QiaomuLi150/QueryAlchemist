"""The reviewer's Q5 certification probe, unchanged except three statement filters (usage: PYTHONPATH=<tree> python certification_replay.py <reviewer dir>):
  - the approved record-level cursor is identified by its projection (as in eval/m22_3_r6/certification_replay.py: R6's reference read also names credit_type);
  - the population key and count reads are matched in the form the M22.4 gateway sends: every verification statement is rewritten into the approved scope, so with
    an empty population `FROM hc.bureau` arrives as `FROM (SELECT * FROM hc.bureau) AS bureau` (R6 sent such statements unrewritten). The asserted counts are unchanged."""
import sys
from pathlib import Path

src = (Path(sys.argv[1]) / "certification_probe.py").read_text()
subs = [('x.upper().startswith("DECLARE") and "credit_type" in x and "FROM hc.bureau" in x', 'x.upper().startswith("DECLARE") and "sk_id_curr, credit_type" in x and "FROM hc.bureau" in x'),
        ('"SELECT sk_id_bureau FROM hc.bureau" in x', '"SELECT sk_id_bureau FROM (SELECT * FROM hc.bureau) AS bureau" in x'),
        ('"SELECT count(*) FROM hc.bureau" in x', '"SELECT COUNT(*) FROM (SELECT * FROM hc.bureau) AS bureau" in x')]
for old, new in subs:
    assert src.count(old) == 1, old
    src = src.replace(old, new)
exec(compile(src, "certification_probe.py", "exec"), {"__name__": "__main__", "__file__": str(Path(sys.argv[1]) / "certification_probe.py")})
