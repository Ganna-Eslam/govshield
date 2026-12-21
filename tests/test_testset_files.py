"""File Test Set (25 cases): see tests/testset_files.py for the cases and the report."""
import pytest

pytest.importorskip("docx")
import testset_files as T          # noqa: E402


def test_there_are_25_cases_with_unique_ids():
    assert len(T.CASES) == 25 and len({c.id for c in T.CASES}) == 25


@pytest.mark.parametrize("case", [c for c in T.CASES if c.expect == "masked"], ids=lambda c: c.id)
def test_every_secret_is_really_in_the_input(case):
    """Otherwise a 'masked' case would pass without proving anything."""
    _, raw = case.build()
    text = T._all_text(raw)
    assert all(s in text for s in case.secrets)


@pytest.mark.parametrize("case", T.CASES, ids=lambda c: c.id)
def test_case(case):
    r = T.run_case(case)
    if case.expect == "blocked":
        assert r["outcome"] == "blocked", "the file was produced but should have been refused"
        assert r["error"] in case.errors, f"refused for another reason: {r['error']}"
    else:
        assert r["outcome"] == "masked", f"refused: {r['error']}"
        assert not r["leaked"], f"{len(r['leaked'])} value(s) still in the output"
