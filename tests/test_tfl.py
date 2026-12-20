import json

import pytest

import tfl


def test_get_tfl_status_calls_fetch_line_status(monkeypatch):
    def fake_fetch_line_status(line_ids):
        assert line_ids == ["victoria"]
        return [
            {
                "id": "victoria",
                "lineStatuses": [{"statusSeverityDescription": "Good Service"}],
            }
        ]

    monkeypatch.setattr(tfl.tfl_status, "fetch_line_status", fake_fetch_line_status)
    result = tfl.get_tfl_status(lines=["victoria"])
    assert "victoria" in result


def test_get_disrupted_lines_filters_out_good_service(monkeypatch):
    def fake_fetch_status_for_modes(modes):
        assert modes == tfl.tfl_status.DEFAULT_RAIL_MODES
        return [
            {
                "id": "victoria",
                "lineStatuses": [{"statusSeverityDescription": "Good Service"}],
            },
            {
                "id": "central",
                "lineStatuses": [
                    {"statusSeverityDescription": "Minor Delays", "reason": "delays"}
                ],
            },
        ]

    monkeypatch.setattr(
        tfl.tfl_status, "fetch_status_for_modes", fake_fetch_status_for_modes
    )
    result = tfl.get_disrupted_lines()
    parsed = json.loads(result)
    assert "central" in parsed
    assert "victoria" not in parsed


def test_find_station_calls_search_stations(monkeypatch):
    def fake_search_stations(query, modes):
        assert query == "waterloo"
        assert modes == tfl.tfl_status.DEFAULT_RAIL_MODES
        return {
            "matches": [
                {
                    "id": "940GZZLUWLO",
                    "name": "Waterloo Underground Station",
                    "modes": ["tube"],
                }
            ]
        }

    monkeypatch.setattr(tfl.tfl_status, "search_stations", fake_search_stations)
    result = json.loads(tfl.find_station(query="waterloo"))
    assert result[0]["id"] == "940GZZLUWLO"


def test_get_arrivals_passes_stop_id_and_line_filter(monkeypatch):
    def fake_fetch_arrivals(stop_id):
        assert stop_id == "940GZZLUWLO"
        return [
            {
                "lineId": "bakerloo",
                "lineName": "Bakerloo",
                "platformName": "P1",
                "destinationName": "Harrow",
                "timeToStation": 120,
            },
            {
                "lineId": "northern",
                "lineName": "Northern",
                "platformName": "P2",
                "destinationName": "Edgware",
                "timeToStation": 60,
            },
        ]

    monkeypatch.setattr(tfl.tfl_status, "fetch_arrivals", fake_fetch_arrivals)
    result = json.loads(tfl.get_arrivals(stop_id="940GZZLUWLO", line_ids=["bakerloo"]))
    assert [a["line"] for a in result] == ["Bakerloo"]


def test_plan_journey_passes_arguments_through(monkeypatch):
    def fake_fetch_journey(origin, destination, preference, step_free, when, when_is):
        assert (origin, destination) == ("940GZZLUWLO", "1000129")
        assert preference == "leastinterchange"
        assert step_free is True
        assert when == "2026-09-21T09:00"
        assert when_is == "arriving"
        return {
            "journeys": [
                {
                    "startDateTime": "s",
                    "arrivalDateTime": "a",
                    "duration": 14,
                    "legs": [],
                }
            ]
        }

    monkeypatch.setattr(tfl.tfl_status, "fetch_journey", fake_fetch_journey)
    result = json.loads(
        tfl.plan_journey(
            origin="940GZZLUWLO",
            destination="1000129",
            preference="leastinterchange",
            step_free=True,
            when="2026-09-21T09:00",
            when_is="arriving",
        )
    )
    assert result[0]["minutes"] == 14


@pytest.mark.parametrize(
    ("tool", "fetch", "arguments"),
    [
        ("get_tfl_status", "fetch_line_status", {"lines": ["victoria"]}),
        ("get_disrupted_lines", "fetch_status_for_modes", {}),
        ("find_station", "search_stations", {"query": "waterloo"}),
        ("get_arrivals", "fetch_arrivals", {"stop_id": "940GZZLUWLO"}),
        ("plan_journey", "fetch_journey", {"origin": "a", "destination": "b"}),
    ],
)
def test_a_failed_tfl_request_is_reported_not_shown_as_empty(
    monkeypatch, tool, fetch, arguments
):
    monkeypatch.setattr(tfl.tfl_status, fetch, lambda *a, **k: None)
    result = getattr(tfl, tool)(**arguments)
    assert "Unable to fetch" in json.loads(result)["result"]
