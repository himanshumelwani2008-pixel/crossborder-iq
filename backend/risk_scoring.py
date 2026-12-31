"""Risk scoring and classification (Backend B, Module 2).

Turns the four rule-check results from ``backend.risk_rules`` into one
assessment. It does not run or change the checks, store anything or call
any service. Payment status belongs to Backend C.

Formula::

    points = sum of the weights of the FLAGGED checks
    if any check is NOT_CHECKED:
        points = max(points, not_checked_minimum_score)
    score = min(points, 100)
"""

from __future__ import annotations

from collections.abc import Sequence

from backend.risk_models import (
    CheckName,
    CheckResult,
    CheckStatus,
    Recommendation,
    RiskAssessment,
    RiskIssue,
    RiskLevel,
    ScoringSettings,
    Severity,
)

__all__ = ["DEFAULT_SCORING", "classify_score", "assess_risk"]

DEFAULT_SCORING = ScoringSettings()

_RECOMMENDATIONS = {
    RiskLevel.LOW: Recommendation.CONTINUE_STANDARD_CHECKS,
    RiskLevel.MEDIUM: Recommendation.REVIEW_REQUIRED,
    RiskLevel.HIGH: Recommendation.MANUAL_REVIEW_BEFORE_PAYMENT,
    RiskLevel.CRITICAL: Recommendation.MANUAL_REVIEW_BEFORE_PAYMENT,
}


def classify_score(score: int, settings: ScoringSettings = DEFAULT_SCORING) -> RiskLevel:
    """Return the level for a score from 0 to 100."""
    if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 100:
        raise ValueError("score must be a whole number from 0 to 100.")
    if score >= settings.critical_threshold:
        return RiskLevel.CRITICAL
    if score >= settings.high_threshold:
        return RiskLevel.HIGH
    if score >= settings.medium_threshold:
        return RiskLevel.MEDIUM
    return RiskLevel.LOW


def _ordered(check_results: Sequence[CheckResult]) -> tuple[CheckResult, ...]:
    """Require each of the four checks exactly once; return them in fixed order.

    This stops one finding being counted twice, and stops a missing check
    being silently treated as clear.
    """
    by_name: dict[CheckName, CheckResult] = {}
    for result in check_results:
        if not (
            isinstance(result, CheckResult)
            and isinstance(result.check, CheckName)
            and isinstance(result.status, CheckStatus)
        ):
            raise ValueError("check_results must contain valid CheckResult objects.")
        if result.check in by_name:
            raise ValueError(f"Check given more than once: {result.check.value}.")
        by_name[result.check] = result
    missing = [c.value for c in CheckName if c not in by_name]
    if missing:
        raise ValueError(f"Missing check results: {', '.join(missing)}.")
    return tuple(by_name[c] for c in CheckName)


def _issue(result: CheckResult, settings: ScoringSettings) -> RiskIssue:
    if result.status == CheckStatus.FLAGGED:
        points = settings.weight_for(result.check)
        severity = Severity(classify_score(points, settings).value)
    else:
        points = 0
        severity = Severity.UNKNOWN
    return RiskIssue(
        result.check,
        result.status,
        severity,
        points,
        result.explanation,
        result.recommendation or "Review this check manually.",
    )


def assess_risk(
    check_results: Sequence[CheckResult],
    settings: ScoringSettings = DEFAULT_SCORING,
) -> RiskAssessment:
    """Score, classify and explain the results of the four checks.

    Raises:
        ValueError: If a check is missing, repeated or invalid.
    """
    results = _ordered(check_results)
    issues = tuple(
        _issue(r, settings) for r in results if r.status != CheckStatus.CLEAR
    )
    flagged = [i for i in issues if i.status == CheckStatus.FLAGGED]
    unchecked = [i for i in issues if i.status == CheckStatus.NOT_CHECKED]

    points = sum(i.points for i in flagged)
    floor_applied = bool(unchecked) and points < settings.not_checked_minimum_score
    if floor_applied:
        points = settings.not_checked_minimum_score
    score = min(points, 100)
    level = classify_score(score, settings)

    parts = [f"Risk score {score}/100 ({level.value})."]
    if flagged:
        parts.append(
            "Flagged: "
            + ", ".join(f"{i.check.value} (+{i.points})" for i in flagged)
            + "."
        )
    if unchecked:
        parts.append(
            "Could not check: " + ", ".join(i.check.value for i in unchecked) + "."
        )
    if floor_applied:
        parts.append(
            "The score was raised to the minimum for incomplete checks "
            f"({settings.not_checked_minimum_score}), because unknown is not safe."
        )
    if not issues:
        parts.append("All four checks ran and found nothing. This does not guarantee safety.")
    parts.append("The score is a rule-based review priority, not a fraud probability.")

    return RiskAssessment(
        risk_score=score,
        risk_level=level,
        recommendation=_RECOMMENDATIONS[level],
        detected_issues=issues,
        explanation=" ".join(parts),
        check_results=results,
    )
