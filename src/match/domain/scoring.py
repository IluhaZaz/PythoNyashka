"""MVP candidate scoring for smart matching.

Weights are start values and will become config in a later iteration.
"""

TAGS_WEIGHT = 0.6
AGE_WEIGHT = 0.2
RECIPROCAL_WEIGHT = 0.2
AGE_TOLERANCE_YEARS = 10


def tags_score(me_tags: list[str], candidate_tags: list[str]) -> float:
    me = set(me_tags)
    candidate = set(candidate_tags)
    if not me and not candidate:
        return 0.5
    if not me or not candidate:
        return 0.0
    return len(me & candidate) / len(me | candidate)


def age_score(me_age: int, candidate_age: int) -> float:
    return max(0.0, 1.0 - abs(me_age - candidate_age) / AGE_TOLERANCE_YEARS)


def score_candidate(
    *,
    me_tags: list[str],
    me_age: int,
    candidate_tags: list[str],
    candidate_age: int,
    has_incoming_like: bool,
) -> float:
    return (
        TAGS_WEIGHT * tags_score(me_tags, candidate_tags)
        + AGE_WEIGHT * age_score(me_age, candidate_age)
        + RECIPROCAL_WEIGHT * (1.0 if has_incoming_like else 0.0)
    )
