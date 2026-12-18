"""Smart Seasonal Lead-Time Calendar Engine (Evergreen + Seasonal 60-90 days ahead)."""

from __future__ import annotations

import calendar as pycal
import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.config import CALENDAR_PATH


@dataclass
class UpcomingEvent:
    event_id: str
    name: str
    event_date: date
    days_until: int
    in_lead_window: bool
    adobe_category_id: int
    commercial_angles: list[str]
    core_keywords: list[str]
    secondary_keywords: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.event_id,
            "name": self.name,
            "event_date": self.event_date.isoformat(),
            "days_until": self.days_until,
            "in_lead_window": self.in_lead_window,
            "adobe_category_id": self.adobe_category_id,
            "commercial_angles": self.commercial_angles,
            "core_keywords": self.core_keywords,
            "secondary_keywords": self.secondary_keywords,
        }


def _nth_weekday_of_month(year: int, month: int, weekday: int, nth: int) -> date:
    """Compute date of nth weekday (Monday=0 .. Sunday=6) in a given year/month."""
    first_weekday, num_days = pycal.monthrange(year, month)
    offset = (weekday - first_weekday) % 7
    day = 1 + offset + (nth - 1) * 7
    day = min(day, num_days)
    return date(year, month, day)


def _resolve_event_date_for_year(event: dict[str, Any], year: int) -> date:
    dtype = event.get("date_type", "fixed")
    if dtype == "lookup":
        dates_map = event.get("dates_by_year", {})
        if str(year) in dates_map:
            return date.fromisoformat(dates_map[str(year)])
        return date(year, int(event.get("fallback_month", 1)), int(event.get("fallback_day", 1)))
    if dtype == "nth_weekday":
        return _nth_weekday_of_month(
            year,
            int(event["month"]),
            int(event["weekday"]),
            int(event["nth"]),
        )
    # fixed
    m = int(event["month"])
    d = int(event["day"])
    _, max_day = pycal.monthrange(year, m)
    return date(year, m, min(d, max_day))


def _next_occurrence(event: dict[str, Any], ref_date: date) -> date:
    """Return the earliest occurrence of event on or after ref_date."""
    candidate = _resolve_event_date_for_year(event, ref_date.year)
    if candidate < ref_date:
        candidate = _resolve_event_date_for_year(event, ref_date.year + 1)
    return candidate


class CalendarEngine:
    """Computes active seasonal production targets (+60 to +90 days ahead) and Evergreen mix."""

    def __init__(self, calendar_path: Path | str | None = None) -> None:
        self.calendar_path = Path(calendar_path) if calendar_path else CALENDAR_PATH
        self._data: dict[str, Any] = {}
        self.reload()

    def reload(self) -> None:
        self._data = json.loads(self.calendar_path.read_text(encoding="utf-8"))

    @property
    def raw(self) -> dict[str, Any]:
        return self._data

    def get_evergreen_themes(self) -> list[dict[str, Any]]:
        return list(self._data.get("evergreen_themes", []))

    def get_matrix_dimensions(self) -> dict[str, Any]:
        return dict(self._data.get("matrix_dimensions", {}))

    def get_seasonal_schedule(
        self,
        reference_date: date | None = None,
        min_days: int = 60,
        max_days: int = 90,
    ) -> dict[str, Any]:
        """Return all upcoming events sorted by days_until, highlighting the 60-90 day production window."""
        ref = reference_date or date.today()
        all_events: list[UpcomingEvent] = []
        for ev in self._data.get("seasonal_events", []):
            ev_date = _next_occurrence(ev, ref)
            days_until = (ev_date - ref).days
            in_window = min_days <= days_until <= max_days
            all_events.append(
                UpcomingEvent(
                    event_id=ev["id"],
                    name=ev["name"],
                    event_date=ev_date,
                    days_until=days_until,
                    in_lead_window=in_window,
                    adobe_category_id=int(ev.get("adobe_category_id", 8)),
                    commercial_angles=list(ev.get("commercial_angles", [])),
                    core_keywords=list(ev.get("core_keywords", [])),
                    secondary_keywords=list(ev.get("secondary_keywords", [])),
                )
            )

        all_events.sort(key=lambda e: e.days_until)
        active = [e for e in all_events if e.in_lead_window]

        # If a specific date has zero events strictly inside [min_days, max_days],
        # identify the nearest upcoming event(s) within [min_days - 20, max_days + 30] as fallback targets.
        fallback_used = False
        active_targets = list(active)
        if not active_targets:
            fallback_used = True
            near = [e for e in all_events if (min_days - 20) <= e.days_until <= (max_days + 35)]
            active_targets = near[:2] if near else all_events[:2]

        window_start = ref + timedelta(days=min_days)
        window_end = ref + timedelta(days=max_days)

        return {
            "reference_date": ref.isoformat(),
            "lead_window_start": window_start.isoformat(),
            "lead_window_end": window_end.isoformat(),
            "min_days": min_days,
            "max_days": max_days,
            "active_window_events": [e.to_dict() for e in active],
            "recommended_seasonal_targets": [e.to_dict() for e in active_targets],
            "fallback_used": fallback_used,
            "all_upcoming_events": [e.to_dict() for e in all_events],
        }

    def plan_batch_slots(
        self,
        total_count: int,
        evergreen_ratio: int = 70,
        reference_date: date | None = None,
        min_days: int = 60,
        max_days: int = 90,
    ) -> list[dict[str, Any]]:
        """
        Return ordered list of `total_count` slot descriptors mixing Evergreen and Seasonal
        according to `evergreen_ratio` (default 70% Evergreen / 30% Seasonal).
        """
        ratio = max(0, min(100, int(evergreen_ratio)))
        ev_count = round(total_count * (ratio / 100.0))
        sea_count = total_count - ev_count

        schedule = self.get_seasonal_schedule(reference_date, min_days=min_days, max_days=max_days)
        seasonal_targets = schedule["recommended_seasonal_targets"]
        evergreen_themes = self.get_evergreen_themes()

        slots: list[dict[str, Any]] = []
        for i in range(ev_count):
            theme = evergreen_themes[i % len(evergreen_themes)]
            slots.append({"theme_type": "evergreen", "theme": theme})

        for j in range(sea_count):
            ev = seasonal_targets[j % len(seasonal_targets)]
            slots.append({"theme_type": "seasonal", "event": ev})

        # Interleave Evergreen and Seasonal so partial batches still maintain balanced output
        interleaved: list[dict[str, Any]] = []
        ev_slots = [s for s in slots if s["theme_type"] == "evergreen"]
        sea_slots = [s for s in slots if s["theme_type"] == "seasonal"]
        while ev_slots or sea_slots:
            if ev_slots:
                interleaved.append(ev_slots.pop(0))
            if ev_slots and len(ev_slots) > len(sea_slots):
                interleaved.append(ev_slots.pop(0))
            if sea_slots:
                interleaved.append(sea_slots.pop(0))
        return interleaved[:total_count]
