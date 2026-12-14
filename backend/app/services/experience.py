"""Total professional experience, computed from dated work entries.

The value is computed by code, never by the LLM, and only when every work
entry has a month-precise start date and either a month-precise end date or is
marked current. Overlapping roles are counted once. Otherwise the result is
None: a year-only date range ("2019 - 2021") could mean anything from 13 to
36 months, so no figure is presented.
"""

from dataclasses import dataclass
from datetime import date

from app.schemas.resume_extraction import WorkExperience

BASIS = "Computed from month-level start and end dates of all work experience entries; overlapping periods are counted once."


@dataclass(frozen=True, slots=True)
class TotalExperience:
    years: float
    months: int
    basis: str = BASIS


def _month_index(value: str | None) -> int | None:
    if value is None or len(value) != 7:  # "YYYY-MM" only
        return None
    year, month = int(value[:4]), int(value[5:7])
    return year * 12 + (month - 1)


def total_experience(entries: list[WorkExperience], today: date | None = None) -> TotalExperience | None:
    if not entries:
        return None
    current = today or date.today()
    current_index = current.year * 12 + (current.month - 1)
    intervals: list[tuple[int, int]] = []
    for entry in entries:
        start = _month_index(entry.start_date)
        end = current_index if entry.is_current else _month_index(entry.end_date)
        if start is None or end is None or end < start or start > current_index:
            return None
        intervals.append((start, min(end, current_index) + 1))  # end month is inclusive

    intervals.sort()
    months = 0
    run_start, run_end = intervals[0]
    for start, end in intervals[1:]:
        if start <= run_end:
            run_end = max(run_end, end)
        else:
            months += run_end - run_start
            run_start, run_end = start, end
    months += run_end - run_start
    return TotalExperience(years=round(months / 12, 1), months=months)
