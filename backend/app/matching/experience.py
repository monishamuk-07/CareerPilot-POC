"""Candidate experience as strict bounds, and its fit with a job's requirement.

Resume dates are often year-only ("2019 - 2021"), which could mean anything from
13 to 36 months. Instead of guessing, two totals are computed from the dates:

* ``min_months``: the least the dates allow (a year-only start is read as
  December, a year-only end as January). Entries without a start date add
  nothing here.
* ``max_months``: the most the dates allow (start in January, end in December,
  never beyond today). It is unknown (None) if any entry lacks dates.

Overlapping roles are counted once. When every date has a month, both bounds
are equal and match the profile's "total experience". Nothing is inferred from
job titles or seniority.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.schemas.resume_extraction import WorkExperience

ABOVE_RANGE_SCORE = 85.0


@dataclass(frozen=True)
class CandidateExperience:
    min_months: int
    max_months: int | None
    entries: int
    undated_entries: int

    @property
    def exact(self) -> bool:
        return self.max_months is not None and self.max_months == self.min_months

    @property
    def min_years(self) -> float:
        return round(self.min_months / 12, 1)

    @property
    def max_years(self) -> float | None:
        return None if self.max_months is None else round(self.max_months / 12, 1)


def _parse(value: str | None) -> tuple[int, int | None] | None:
    """(year, month or None) from "YYYY" or "YYYY-MM"."""
    if not value:
        return None
    try:
        if len(value) == 7:
            return int(value[:4]), int(value[5:7])
        if len(value) == 4:
            return int(value), None
    except ValueError:
        return None
    return None


def _index(year: int, month: int) -> int:
    return year * 12 + (month - 1)


def _union_months(intervals: Sequence[tuple[int, int]]) -> int:
    """Total months covered by inclusive [start, end] month intervals, counting overlaps once."""
    spans = sorted((start, end + 1) for start, end in intervals if end >= start)
    if not spans:
        return 0
    total = 0
    run_start, run_end = spans[0]
    for start, end in spans[1:]:
        if start <= run_end:
            run_end = max(run_end, end)
        else:
            total += run_end - run_start
            run_start, run_end = start, end
    return total + (run_end - run_start)


def candidate_experience(entries: Sequence[WorkExperience], today: date) -> CandidateExperience:
    now = _index(today.year, today.month)
    lower: list[tuple[int, int]] = []
    upper: list[tuple[int, int]] = []
    upper_known = True
    undated = 0
    for entry in entries:
        start = _parse(entry.start_date)
        end = None if entry.is_current else _parse(entry.end_date)
        if start is None or (end is None and not entry.is_current):
            undated += 1
            upper_known = False
            continue
        start_year, start_month = start
        late_start = _index(start_year, start_month or 12)
        early_start = _index(start_year, start_month or 1)
        if entry.is_current:
            early_end = late_end = now
        else:
            assert end is not None
            end_year, end_month = end
            early_end = _index(end_year, end_month or 1)
            late_end = _index(end_year, end_month or 12)
        if early_start > now:
            continue  # a future start date says nothing about experience so far
        lower.append((late_start, min(early_end, now)))
        upper.append((early_start, min(late_end, now)))
    return CandidateExperience(
        min_months=_union_months(lower),
        max_months=_union_months(upper) if upper_known and entries else None,
        entries=len(entries),
        undated_entries=undated,
    )


@dataclass(frozen=True)
class ExperienceFit:
    """``score`` is None when the fit cannot be determined from the available facts."""

    score: float | None
    status: str  # meets | above_range | below | ambiguous | job_unspecified | candidate_unknown
    required_min: int | None
    required_max: int | None


def experience_fit(candidate: CandidateExperience, required_min: int | None, required_max: int | None) -> ExperienceFit:
    if required_min is None and required_max is None:
        return ExperienceFit(None, "job_unspecified", required_min, required_max)
    minimum = required_min or 0
    low_years = candidate.min_months / 12
    high_years = None if candidate.max_months is None else candidate.max_months / 12
    if low_years >= minimum:
        if required_max is not None and low_years > required_max:
            return ExperienceFit(ABOVE_RANGE_SCORE, "above_range", required_min, required_max)
        return ExperienceFit(100.0, "meets", required_min, required_max)
    if high_years is not None and high_years < minimum:
        return ExperienceFit(round(100.0 * high_years / minimum, 1), "below", required_min, required_max)
    if candidate.entries == 0:
        return ExperienceFit(None, "candidate_unknown", required_min, required_max)
    return ExperienceFit(None, "ambiguous", required_min, required_max)
