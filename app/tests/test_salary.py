"""Salary parsing tests."""

from app.utils.salary import parse_salary_to_lpa


def test_inr_lpa():
    low, high = parse_salary_to_lpa("6-12 LPA")
    assert low == 6.0 and high == 12.0


def test_unparseable():
    low, high = parse_salary_to_lpa("negotiable")
    assert low == 0.0 and high == 0.0