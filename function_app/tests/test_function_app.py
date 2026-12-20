import json

import pytest

import function_app


def test_get_tfl_status_returns_formatted_json(monkeypatch):
    def fake_fetch_line_status(line_ids):
        assert line_ids == ["victoria"]
        return [
            {
                "id": "victoria",
                "lineStatuses": [{"statusSeverityDescription": "Good Service"}],
            }
        ]

    monkeypatch.setattr(
        function_app.tfl_status, "fetch_line_status", fake_fetch_line_status
    )
    context = json.dumps({"arguments": {"lines": ["victoria"]}})
    result = function_app.get_tfl_status(context=context)
    assert "victoria" in result


def test_get_tfl_status_missing_lines_returns_error():
    context = json.dumps({"arguments": {}})
    result = function_app.get_tfl_status(context=context)
    assert json.loads(result) == {"error": "lines is required"}


def test_get_disrupted_lines_returns_formatted_json(monkeypatch):
    def fake_fetch_status_for_modes(modes):
        assert modes == function_app.tfl_status.DEFAULT_RAIL_MODES
        return [
            {
                "id": "central",
                "lineStatuses": [
                    {"statusSeverityDescription": "Minor Delays", "reason": "delays"}
                ],
            }
        ]

    monkeypatch.setattr(
        function_app.tfl_status, "fetch_status_for_modes", fake_fetch_status_for_modes
    )
    context = json.dumps({"arguments": {}})
    result = function_app.get_disrupted_lines(context=context)
    assert "central" in result


def test_get_disrupted_lines_returns_clean_message_when_nothing_disrupted(monkeypatch):
    monkeypatch.setattr(
        function_app.tfl_status,
        "fetch_status_for_modes",
        lambda modes: [
            {
                "id": "victoria",
                "lineStatuses": [{"statusSeverityDescription": "Good Service"}],
            }
        ],
    )
    context = json.dumps({"arguments": {}})
    result = function_app.get_disrupted_lines(context=context)
    assert json.loads(result) == {"result": "No disruptions reported."}


def test_find_station_returns_formatted_json(monkeypatch):
    def fake_search_stations(query, modes):
        assert query == "waterloo"
        assert modes == function_app.tfl_status.DEFAULT_RAIL_MODES
        return {
            "matches": [
                {
                    "id": "940GZZLUWLO",
                    "name": "Waterloo Underground Station",
                    "modes": ["tube"],
                }
            ]
        }

    monkeypatch.setattr(
        function_app.tfl_status, "search_stations", fake_search_stations
    )
    context = json.dumps({"arguments": {"query": "waterloo"}})
    result = json.loads(function_app.find_station(context=context))
    assert result[0]["id"] == "940GZZLUWLO"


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
    monkeypatch.setattr(function_app.tfl_status, fetch, lambda *a, **k: None)
    result = getattr(function_app, tool)(context=json.dumps({"arguments": arguments}))
    assert "Unable to fetch" in json.loads(result)["result"]


def test_get_arrivals_returns_formatted_json(monkeypatch):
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

    monkeypatch.setattr(function_app.tfl_status, "fetch_arrivals", fake_fetch_arrivals)
    context = json.dumps(
        {"arguments": {"stop_id": "940GZZLUWLO", "line_ids": ["bakerloo"]}}
    )
    result = json.loads(function_app.get_arrivals(context=context))
    assert [a["line"] for a in result] == ["Bakerloo"]


def test_plan_journey_passes_optional_arguments(monkeypatch):
    seen = {}

    def fake_fetch_journey(origin, destination, preference, step_free, when, when_is):
        seen.update(
            preference=preference, step_free=step_free, when=when, when_is=when_is
        )
        return {"journeys": []}

    monkeypatch.setattr(function_app.tfl_status, "fetch_journey", fake_fetch_journey)
    context = json.dumps(
        {
            "arguments": {
                "origin": "a",
                "destination": "b",
                "preference": "leastwalking",
                "step_free": True,
                "when": "2026-09-21T09:00",
                "when_is": "arriving",
            }
        }
    )
    function_app.plan_journey(context=context)
    assert seen == {
        "preference": "leastwalking",
        "step_free": True,
        "when": "2026-09-21T09:00",
        "when_is": "arriving",
    }


def test_plan_journey_reports_bad_when_as_a_result():
    context = json.dumps(
        {"arguments": {"origin": "a", "destination": "b", "when": "tomorrow"}}
    )
    result = json.loads(function_app.plan_journey(context=context))
    assert "ISO local London time" in result["result"]


def _fail_if_called(*args, **kwargs):
    raise AssertionError("TFL must not be called with invalid arguments")


@pytest.mark.parametrize("bad", ["victoria"])
def test_get_tfl_status_rejects_lines_that_are_not_a_list_of_strings(monkeypatch, bad):
    monkeypatch.setattr(function_app.tfl_status, "fetch_line_status", _fail_if_called)
    context = json.dumps({"arguments": {"lines": bad}})
    result = function_app.get_tfl_status(context=context)
    assert json.loads(result) == {"error": "lines must be a list of strings"}


@pytest.mark.parametrize("bad", ["tube"])
def test_get_disrupted_lines_rejects_modes_that_are_not_a_list_of_strings(
    monkeypatch, bad
):
    monkeypatch.setattr(
        function_app.tfl_status, "fetch_status_for_modes", _fail_if_called
    )
    context = json.dumps({"arguments": {"modes": bad}})
    result = function_app.get_disrupted_lines(context=context)
    assert json.loads(result) == {"error": "modes must be a list of strings"}


@pytest.mark.parametrize("bad", ["victoria"])
def test_get_arrivals_rejects_line_ids_that_are_not_a_list_of_strings(monkeypatch, bad):
    monkeypatch.setattr(function_app.tfl_status, "fetch_arrivals", _fail_if_called)
    context = json.dumps({"arguments": {"stop_id": "940GZZLUWLO", "line_ids": bad}})
    result = function_app.get_arrivals(context=context)
    assert json.loads(result) == {"error": "line_ids must be a list of strings"}
