from parity.test_support.service import _normalize  # smelt: ignore[tests/private-access] -- kept


def test_line_suppression():  # smelt: ignore[tests/missing-outcome-check] -- kept
    _normalize("A")


def test_unsuppressed():
    _normalize("A")
