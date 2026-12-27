"""The generator reproducibility harness, tested with stand-in scripts (the real original generator is checked by the owner-supplied file, never here)."""
import json
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evaluation" / "original_assets"))
import check_generator as CG  # noqa: E402

from nl2sql.original_db import identity as ID  # noqa: E402


def script(tmp_path, body: str) -> Path:
    p = tmp_path / "gen.py"
    p.write_text(textwrap.dedent(body))
    return p


def test_a_script_that_is_not_the_registered_original_is_not_run_by_default(tmp_path):
    rep = CG.run(script(tmp_path, "print('hi')"), 30, [], False)
    assert rep["verdict"] == "HASH_MISMATCH" and rep["registered_sha256"] == ID.GENERATOR_SHA256


def test_identical_output_is_recognised_and_the_snapshot_is_untouched(tmp_path):
    before = ID.sha256_file(ID.SNAPSHOT)
    rep = CG.run(script(tmp_path, f"import shutil; shutil.copy({str(ID.SNAPSHOT)!r}, 'out.json')"), 60, [], True)
    assert rep["verdict"] == "IDENTICAL_BYTES" and ID.sha256_file(ID.SNAPSHOT) == before


def test_reformatted_but_equal_content_is_distinguished_from_a_difference(tmp_path):
    rep = CG.run(script(tmp_path, f"import json; d = json.load(open({str(ID.SNAPSHOT)!r})); json.dump(d, open('out.json', 'w'), indent=2)"), 60, [], True)
    assert rep["verdict"] == "IDENTICAL_CONTENT"


def test_a_regenerated_file_that_differs_is_reported_cell_by_cell_not_adopted(tmp_path):
    body = f"""
        import json
        d = json.load(open({str(ID.SNAPSHOT)!r}))
        t = d['tables'][3]; col = t['columns'][2]['name']
        t['rows'][5][col] = 'CHANGED'
        d['tables'][4]['introduction'] += ' extra'
        json.dump(d, open('out.json', 'w'))
    """
    before = ID.sha256_file(ID.SNAPSHOT)
    rep = CG.run(script(tmp_path, body), 60, [], True)
    assert rep["verdict"] == "DIFFERS" and rep["diff"]["counts"]["differing_cells"] == 1 and rep["diff"]["counts"]["schema_differences"] == 1
    assert rep["diff"]["cells"][0]["regenerated"] == "CHANGED" and ID.sha256_file(ID.SNAPSHOT) == before


def test_failures_and_missing_output_are_reported(tmp_path):
    assert CG.run(script(tmp_path, "raise SystemExit(3)"), 30, [], True)["verdict"] == "SCRIPT_FAILED"
    assert CG.run(script(tmp_path, "print('writes nothing')"), 30, [], True)["verdict"] == "NO_OUTPUT"
    assert CG.run(tmp_path / "missing.py", 30, [], True)["verdict"] == "NO_OUTPUT"
