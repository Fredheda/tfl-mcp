import json
from datetime import datetime, timezone

from tfl_status_agent import tools


def test_get_current_time_reports_london_local_time_during_bst(monkeypatch):
    # 23:30 UTC on 1 July is 00:30 on 2 July in London (BST, UTC+1).
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 7, 1, 23, 30, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(tools, "datetime", FixedDatetime)

    result = json.loads(tools.get_current_time.invoke({}))

    assert result == {"london_time": "2026-07-02T00:30", "weekday": "Thursday"}
