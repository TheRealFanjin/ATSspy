import json
import re

from ATSspy.models import JobPosting


def _contains_term(text: str, term: str) -> bool:
    # Word-boundary match so short/generic terms like "it" don't match
    # substrings inside unrelated words (e.g. "Disability").
    return re.search(rf"\b{re.escape(term)}\b", text) is not None


def _op_include_any(text: str, terms: list[str]) -> bool:
    return any(_contains_term(text, t) for t in terms)


def _op_exclude_any(text: str, terms: list[str]) -> bool:
    return not any(_contains_term(text, t) for t in terms)


def _op_exclude_any_unless(text: str, terms: list[str], unless_any: list[str]) -> bool:
    # Reject if any `terms` (e.g. foreign countries) is present, UNLESS an
    # `unless_any` override (e.g. a US location) also appears — this keeps a
    # posting that spans both, like "Remote US; Toronto, Canada".
    if any(_contains_term(text, t) for t in unless_any):
        return True
    return not any(_contains_term(text, t) for t in terms)


# Adding a clause type later (e.g. regex match, min/max date) is a matter of
# registering a new "op" here — matches() itself doesn't need to change.
_OPS = {
    "include_any": _op_include_any,
    "exclude_any": _op_exclude_any,
    "exclude_any_unless": _op_exclude_any_unless,
}


def load_rules(path: str) -> dict:
    with open(path, "r") as f:
        return json.load(f)


def matches(job: JobPosting, rule: dict) -> bool:
    for clause in rule["clauses"]:
        text = str(getattr(job, clause["field"])).lower()
        op = _OPS[clause["op"]]
        params = {k: v for k, v in clause.items() if k not in ("op", "field")}
        if not op(text, **params):
            return False
    return True
