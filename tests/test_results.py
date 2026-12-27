"""The results table must name tests that exist."""
from pathlib import Path

from app.make_test_results import CASES


def test_every_named_test_exists():
    assert list(CASES) == [1, 2, 3, 4, 5, 6, 7, 8]
    for _, name, _ in CASES.values():
        file, test = name.split("::")
        assert f"def {test}(" in (Path(__file__).parent / file).read_text(encoding="utf-8")
