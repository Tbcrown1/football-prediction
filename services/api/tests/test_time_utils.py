import unittest
from datetime import datetime, timezone

from app.time_utils import forecast_calendar_date


class ForecastCalendarDateTests(unittest.TestCase):
    def test_utc_before_midnight_maps_to_next_nigeria_date(self):
        instant = datetime(2026, 12, 19, 23, 30, tzinfo=timezone.utc)
        self.assertEqual(forecast_calendar_date(instant), "2026-12-20")

    def test_utc_after_midnight_keeps_nigeria_calendar_date(self):
        instant = datetime(2026, 12, 20, 0, 30, tzinfo=timezone.utc)
        self.assertEqual(forecast_calendar_date(instant), "2026-12-20")

    def test_naive_datetime_is_treated_as_utc(self):
        instant = datetime(2026, 12, 19, 23, 30)
        self.assertEqual(forecast_calendar_date(instant), "2026-12-20")


if __name__ == "__main__":
    unittest.main()
