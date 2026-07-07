"""Tests for ATSspy.filtering — the pure job-matching logic.

These are the highest-value tests: the matcher decides what does and doesn't
trigger a Discord alert, and its word-boundary handling guards against
false-positive matches on short/generic terms like "it".
"""

import pytest

from ATSspy import config
from ATSspy.filtering import (
    _contains_term,
    _op_exclude_any,
    _op_exclude_any_unless,
    _op_include_any,
    load_rules,
    matches,
)
from tests.conftest import make_job


@pytest.fixture(scope="module")
def rule():
    """The real production rule from data/filters.json."""
    return load_rules(config.DEFAULT_FILTERS_PATH)["swe_internships_2027"]


# ---------------------------------------------------------------------------
# _contains_term — word-boundary matching (text is already lowercased by matches)
# ---------------------------------------------------------------------------

def test_contains_term_matches_whole_word():
    assert _contains_term("it intern", "it") is True


def test_contains_term_matches_multiword_term():
    assert _contains_term("software engineer internship", "software engineer") is True


@pytest.mark.parametrize("text", ["disability insurance", "editor role", "monitor team"])
def test_contains_term_rejects_substring_false_positives(text):
    # "it" is a substring of each of these words but never a standalone word —
    # the \b boundary is exactly what stops these from matching.
    assert _contains_term(text, "it") is False


def test_contains_term_escapes_regex_metacharacters():
    # The "." must be matched literally, not as regex "any char" — otherwise
    # "nodexjs" would spuriously match the term "node.js".
    assert _contains_term("node.js engineer", "node.js") is True
    assert _contains_term("nodexjs engineer", "node.js") is False


# ---------------------------------------------------------------------------
# include/exclude operators
# ---------------------------------------------------------------------------

def test_include_any_true_when_one_matches():
    assert _op_include_any("backend intern", ["frontend", "backend"]) is True


def test_include_any_false_when_none_match():
    assert _op_include_any("marketing lead", ["frontend", "backend"]) is False


def test_exclude_any_is_inverse_of_include():
    assert _op_exclude_any("senior engineer", ["senior", "staff"]) is False
    assert _op_exclude_any("software intern", ["senior", "staff"]) is True


def test_exclude_any_unless_rejects_pure_foreign():
    assert _op_exclude_any_unless("toronto, canada", ["canada"], ["us"]) is False


def test_exclude_any_unless_keeps_when_override_present():
    # Foreign country present, but so is a US signal — keep it.
    assert _op_exclude_any_unless("remote us; toronto, canada", ["canada"], ["us"]) is True


def test_exclude_any_unless_keeps_when_no_foreign_term():
    # No listed country at all (bare city) — nothing to exclude, so keep.
    assert _op_exclude_any_unless("raleigh", ["canada"], ["us"]) is True


def test_exclude_any_unless_override_is_word_bounded():
    # "us" must not match inside "Belarus"; with no US signal the foreign row drops.
    assert _op_exclude_any_unless("minsk, belarus", ["belarus"], ["us"]) is False


# ---------------------------------------------------------------------------
# matches() end-to-end against the real swe_internships_2027 rule
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "title",
    [
        "Software Engineer Internship - Summer 2027",
        "Backend Intern (Summer)",
        "Full Stack Software Engineering Intern, Summer 2027",
        "IT Support Internship - Summer 2027",
    ],
)
def test_matches_accepts_target_roles(rule, title):
    assert matches(make_job(title=title), rule) is True


@pytest.mark.parametrize(
    "title, reason",
    [
        ("Senior Software Engineer Internship Summer 2027", "excluded: senior"),
        ("Marketing Internship Summer 2027", "excluded: marketing / no eng term"),
        ("Software Engineer 2027", "no intern term"),
        ("Software Engineer Internship", "no 2027/summer term"),
        ("Disability Advocate Internship Summer 2027", "no eng term (it not a whole word)"),
    ],
)
def test_matches_rejects_nontarget_roles(rule, title, reason):
    assert matches(make_job(title=title), rule) is False, reason


def test_matches_is_case_insensitive(rule):
    assert matches(make_job(title="SOFTWARE ENGINEER INTERNSHIP SUMMER 2027"), rule) is True


def test_matches_requires_all_clauses(rule):
    # Dropping the single "2027"/"summer" token flips a passing title to failing,
    # proving the clauses are AND-ed together.
    passing = "Software Engineer Internship Summer 2027"
    failing = "Software Engineer Internship 2026"  # wrong year, no "summer"
    assert matches(make_job(title=passing), rule) is True
    assert matches(make_job(title=failing), rule) is False
