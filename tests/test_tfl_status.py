import json
from urllib.parse import parse_qs, urlparse

import pytest
import requests

import tfl_status


def test_make_tfl_request_returns_none_on_request_exception(monkeypatch):
    def fake_get(url, timeout):
        raise requests.exceptions.ConnectionError("boom")

    monkeypatch.setattr(tfl_status.requests, "get", fake_get)
    result = tfl_status.make_tfl_request("http://example.com")
    assert result is None


def test_fetch_status_for_modes_batches_modes_into_one_request(monkeypatch):
    seen_urls = []

    def fake_make_tfl_request(url):
        seen_urls.append(url)
        return [{"id": "victoria", "lineStatuses": []}]

    monkeypatch.setattr(tfl_status, "make_tfl_request", fake_make_tfl_request)
    result = tfl_status.fetch_status_for_modes(["tube", "dlr"])
    assert seen_urls == ["https://api.tfl.gov.uk/Line/Mode/tube,dlr/Status"]
    assert result == [{"id": "victoria", "lineStatuses": []}]


def test_filter_disrupted_drops_good_service_lines():
    lines = [
        {
            "id": "victoria",
            "lineStatuses": [{"statusSeverityDescription": "Good Service"}],
        },
        {
            "id": "central",
            "lineStatuses": [{"statusSeverityDescription": "Minor Delays"}],
        },
    ]
    result = tfl_status.filter_disrupted(lines)
    assert [line["id"] for line in result] == ["central"]


def test_format_status_basic_good_service():
    lines = [
        {
            "id": "victoria",
            "lineStatuses": [{"statusSeverityDescription": "Good Service"}],
        }
    ]
    result = json.loads(tfl_status.format_status(lines))
    assert result == {
        "victoria": [{"status": "Good Service", "reason": "No disruption"}]
    }


def test_format_status_includes_nonempty_affected_stops():
    lines = [
        {
            "id": "mildmay",
            "lineStatuses": [
                {
                    "statusSeverityDescription": "Part Closure",
                    "reason": "Mildmay line: closed between Highbury & Islington and Stratford.",
                    "disruption": {
                        "category": "PlannedWork",
                        "affectedStops": [{"id": "940GZZLUHAI"}],
                        "affectedRoutes": [],
                    },
                }
            ],
        }
    ]
    result = json.loads(tfl_status.format_status(lines))
    assert result["mildmay"][0]["affectedStops"] == [{"id": "940GZZLUHAI"}]


def test_search_stations_builds_query_and_mode_params(monkeypatch):
    seen_urls = []

    def fake_make_tfl_request(url):
        seen_urls.append(url)
        return {"matches": []}

    monkeypatch.setattr(tfl_status, "make_tfl_request", fake_make_tfl_request)
    tfl_status.search_stations("kings cross", ["tube", "dlr"], max_results=3)
    parsed = urlparse(seen_urls[0])
    assert parsed.path == "/StopPoint/Search"
    assert parse_qs(parsed.query) == {
        "query": ["kings cross"],
        "modes": ["tube,dlr"],
        "maxResults": ["3"],
    }


def test_format_stations_lists_ids_name_and_modes_only():
    data = {
        "matches": [
            {
                "id": "HUBKGX",
                "icsId": "1000129",
                "name": "King's Cross & St Pancras International",
                "modes": ["tube", "national-rail"],
                "lat": 51.53,
                "lon": -0.12,
            }
        ]
    }
    result = json.loads(tfl_status.format_stations(data))
    assert result == [
        {
            "id": "HUBKGX",
            "journey_id": "1000129",
            "name": "King's Cross & St Pancras International",
            "modes": ["tube", "national-rail"],
        }
    ]


def test_format_stations_journey_id_falls_back_to_id_without_ics_id():
    data = {
        "matches": [
            {
                "id": "940GZZLUWLO",
                "name": "Waterloo Underground Station",
                "modes": ["tube"],
            }
        ]
    }
    result = json.loads(tfl_status.format_stations(data))
    assert result[0]["journey_id"] == "940GZZLUWLO"


def _arrival(
    line_id, line_name, seconds, platform="Platform 1", destination="Somewhere"
):
    return {
        "lineId": line_id,
        "lineName": line_name,
        "platformName": platform,
        "destinationName": destination,
        "timeToStation": seconds,
    }


def test_fetch_arrivals_expands_a_hub_to_its_tfl_rail_children(monkeypatch):
    seen_urls = []
    hub = {
        "id": "HUBKGX",
        "children": [
            {"id": "490G00005909", "modes": ["bus"]},
            {"id": "910GKNGX", "modes": ["national-rail"]},
            {"id": "940GZZLUKSX", "modes": ["tube"]},
            {"id": "910GHGHI", "modes": ["overground", "national-rail"]},
        ],
    }

    def fake_make_tfl_request(url):
        seen_urls.append(url)
        if url.endswith("/StopPoint/HUBKGX"):
            return hub
        return [{"lineId": "victoria", "timeToStation": 60}]

    monkeypatch.setattr(tfl_status, "make_tfl_request", fake_make_tfl_request)
    result = tfl_status.fetch_arrivals("HUBKGX")
    assert seen_urls == [
        "https://api.tfl.gov.uk/StopPoint/HUBKGX",
        "https://api.tfl.gov.uk/StopPoint/940GZZLUKSX/Arrivals",
        "https://api.tfl.gov.uk/StopPoint/910GHGHI/Arrivals",
    ]
    assert result is not None
    assert len(result) == 2


def test_fetch_arrivals_returns_none_when_hub_lookup_fails(monkeypatch):
    monkeypatch.setattr(tfl_status, "make_tfl_request", lambda url: None)
    assert tfl_status.fetch_arrivals("HUBKGX") is None


def test_fetch_arrivals_returns_none_when_a_child_lookup_fails(monkeypatch):
    def fake_make_tfl_request(url):
        if url.endswith("/StopPoint/HUBKGX"):
            return {
                "id": "HUBKGX",
                "children": [{"id": "940GZZLUKSX", "modes": ["tube"]}],
            }
        return None

    monkeypatch.setattr(tfl_status, "make_tfl_request", fake_make_tfl_request)
    assert tfl_status.fetch_arrivals("HUBKGX") is None


def test_journey_params_adds_step_free_preference():
    params = tfl_status.journey_params("leasttime", True, None, "departing")
    assert params["accessibilityPreference"] == "StepFreeToVehicle,StepFreeToPlatform"


def test_journey_params_converts_when_to_tfl_date_time_and_direction():
    params = tfl_status.journey_params(
        "leasttime", False, "2026-09-21T09:05", "arriving"
    )
    assert params["date"] == "20260921"
    assert params["time"] == "0905"
    assert params["timeIs"] == "Arriving"


def test_journey_params_rejects_unknown_preference():
    with pytest.raises(ValueError, match="preference must be one of"):
        tfl_status.journey_params("fastest", False, None, "departing")


def test_journey_params_rejects_unparseable_when():
    with pytest.raises(ValueError, match="ISO local London time"):
        tfl_status.journey_params("leasttime", False, "tomorrow", "departing")


def test_journey_params_rejects_when_with_utc_offset():
    with pytest.raises(ValueError, match="without a UTC offset"):
        tfl_status.journey_params(
            "leasttime", False, "2026-09-21T09:00+01:00", "departing"
        )


def _journey_response():
    return {
        "journeys": [
            {
                "startDateTime": "2026-09-21T08:40:00",
                "arrivalDateTime": "2026-09-21T08:54:00",
                "duration": 14,
                "legs": [
                    {
                        "mode": {"id": "walking"},
                        "duration": 3,
                        "departurePoint": {
                            "commonName": "Waterloo Underground Station"
                        },
                        "arrivalPoint": {"commonName": "Waterloo Station"},
                        "routeOptions": [{"name": ""}],
                        "disruptions": [],
                    },
                    {
                        "mode": {"id": "tube"},
                        "duration": 11,
                        "departurePoint": {
                            "commonName": "Waterloo Underground Station"
                        },
                        "arrivalPoint": {
                            "commonName": "King's Cross St. Pancras Underground Station"
                        },
                        "routeOptions": [{"name": "Northern"}],
                        "disruptions": [
                            {"description": "Northern line: minor delays."},
                            {"description": ""},
                        ],
                    },
                ],
            }
        ]
    }


def test_fetch_journey_builds_url_from_ids_and_params(monkeypatch):
    seen_urls = []

    def fake_make_tfl_request(url):
        seen_urls.append(url)
        return {"journeys": []}

    monkeypatch.setattr(tfl_status, "make_tfl_request", fake_make_tfl_request)
    tfl_status.fetch_journey(
        "940GZZLUWLO",
        "1000129",
        "leastinterchange",
        True,
        "2026-09-21T09:00",
        "arriving",
    )
    parsed = urlparse(seen_urls[0])
    assert parsed.path == "/Journey/JourneyResults/940GZZLUWLO/to/1000129"
    assert parse_qs(parsed.query) == {
        "journeyPreference": ["LeastInterchange"],
        "accessibilityPreference": ["StepFreeToVehicle,StepFreeToPlatform"],
        "date": ["20260921"],
        "time": ["0900"],
        "timeIs": ["Arriving"],
    }


def test_fetch_status_for_modes_quotes_each_mode(monkeypatch):
    seen_urls = _record_urls(monkeypatch)
    tfl_status.fetch_status_for_modes(["tube", HOSTILE])
    assert seen_urls == [
        f"https://api.tfl.gov.uk/Line/Mode/tube,{HOSTILE_QUOTED}/Status"
    ]


def test_fetch_journey_quotes_hostile_ids(monkeypatch):
    seen_urls = []
    monkeypatch.setattr(
        tfl_status, "make_tfl_request", lambda url: seen_urls.append(url) or {}
    )
    tfl_status.fetch_journey("a/../b?x#y", "940GZZLUKSX")
    assert "/JourneyResults/a%2F..%2Fb%3Fx%23y/to/940GZZLUKSX" in seen_urls[0]


def test_fetch_journey_keeps_lat_lon_commas_in_path(monkeypatch):
    seen_urls = []
    monkeypatch.setattr(
        tfl_status, "make_tfl_request", lambda url: seen_urls.append(url) or {}
    )
    tfl_status.fetch_journey("51.5,-0.12", "940GZZLUKSX")
    assert "/JourneyResults/51.5,-0.12/to/940GZZLUKSX" in seen_urls[0]


def test_format_journeys_summarises_legs_and_omits_empty_fields():
    result = json.loads(tfl_status.format_journeys(_journey_response()))
    assert result[0]["minutes"] == 14
    assert result[0]["depart"] == "2026-09-21T08:40:00"
    assert result[0]["arrive"] == "2026-09-21T08:54:00"
    walk, tube = result[0]["legs"]
    assert walk == {
        "mode": "walking",
        "from": "Waterloo Underground Station",
        "to": "Waterloo Station",
        "minutes": 3,
    }
    assert tube["line"] == "Northern"
    assert tube["disruptions"] == ["Northern line: minor delays."]


def test_format_journeys_reports_ambiguous_locations():
    disambiguation = {"fromLocationDisambiguation": {"matchStatus": "list"}}
    result = json.loads(tfl_status.format_journeys(disambiguation))
    assert "find_station" in result["result"]


def test_format_arrivals_sorts_soonest_first_and_converts_to_minutes():
    arrivals = [
        _arrival("northern", "Northern", 600, destination="Edgware"),
        _arrival("bakerloo", "Bakerloo", 120, destination="Harrow & Wealdstone"),
    ]
    result = json.loads(tfl_status.format_arrivals(arrivals))
    assert [a["line"] for a in result] == ["Bakerloo", "Northern"]
    assert result[0] == {
        "line": "Bakerloo",
        "platform": "Platform 1",
        "destination": "Harrow & Wealdstone",
        "minutes": 2,
    }


def test_format_arrivals_filters_by_line_ids():
    arrivals = [
        _arrival("northern", "Northern", 60),
        _arrival("bakerloo", "Bakerloo", 120),
    ]
    result = json.loads(tfl_status.format_arrivals(arrivals, line_ids=["Bakerloo"]))
    assert [a["line"] for a in result] == ["Bakerloo"]


# A caller-supplied id must stay one path segment: "/", "?" and "#" are
# percent-encoded, commas between ids are kept.
HOSTILE = "a/../b?x#y"
HOSTILE_QUOTED = "a%2F..%2Fb%3Fx%23y"


def _record_urls(monkeypatch):
    seen_urls = []

    def fake_make_tfl_request(url):
        seen_urls.append(url)
        return []

    monkeypatch.setattr(tfl_status, "make_tfl_request", fake_make_tfl_request)
    return seen_urls


def test_fetch_line_status_quotes_each_id(monkeypatch):
    seen_urls = _record_urls(monkeypatch)
    tfl_status.fetch_line_status(["victoria", HOSTILE])
    assert seen_urls == [
        f"https://api.tfl.gov.uk/Line/victoria,{HOSTILE_QUOTED}/Status"
    ]


def test_fetch_arrivals_quotes_the_stop_id(monkeypatch):
    seen_urls = _record_urls(monkeypatch)
    tfl_status.fetch_arrivals(HOSTILE)
    assert seen_urls == [f"https://api.tfl.gov.uk/StopPoint/{HOSTILE_QUOTED}/Arrivals"]


def test_fetch_arrivals_quotes_a_hub_id_and_its_children(monkeypatch):
    seen_urls = []

    def fake_make_tfl_request(url):
        seen_urls.append(url)
        if url.endswith("/Arrivals"):
            return []
        return {"children": [{"id": HOSTILE, "modes": ["tube"]}]}

    monkeypatch.setattr(tfl_status, "make_tfl_request", fake_make_tfl_request)
    tfl_status.fetch_arrivals("HUB/../x")
    assert seen_urls == [
        "https://api.tfl.gov.uk/StopPoint/HUB%2F..%2Fx",
        f"https://api.tfl.gov.uk/StopPoint/{HOSTILE_QUOTED}/Arrivals",
    ]


@pytest.mark.parametrize("bad_id", [".", ".."])
@pytest.mark.parametrize(
    "fetch",
    [
        lambda bad_id: tfl_status.fetch_line_status([bad_id]),
        lambda bad_id: tfl_status.fetch_status_for_modes([bad_id]),
        tfl_status.fetch_arrivals,
    ],
    ids=["line_status", "status_for_modes", "arrivals"],
)
def test_fetch_returns_none_for_an_invalid_id(monkeypatch, fetch, bad_id):
    seen_urls = _record_urls(monkeypatch)
    assert fetch(bad_id) is None
    assert seen_urls == []


def test_fetch_arrivals_returns_none_for_an_invalid_child_id(monkeypatch):
    seen_urls = []

    def fake_make_tfl_request(url):
        seen_urls.append(url)
        if url.endswith("/Arrivals"):
            return []
        return {
            "children": [
                {"id": "940GZZLUKSX", "modes": ["tube"]},
                {"id": "..", "modes": ["tube"]},
            ]
        }

    monkeypatch.setattr(tfl_status, "make_tfl_request", fake_make_tfl_request)
    assert tfl_status.fetch_arrivals("HUBKGX") is None
    assert seen_urls == ["https://api.tfl.gov.uk/StopPoint/HUBKGX"]


@pytest.mark.parametrize("bad_id", [".", ".."])
@pytest.mark.parametrize("field", ["origin", "destination"])
def test_fetch_journey_rejects_an_invalid_id(monkeypatch, field, bad_id):
    seen_urls = _record_urls(monkeypatch)
    locations = {"origin": "1000173", "destination": "51.5,-0.1", field: bad_id}
    with pytest.raises(ValueError, match="id from find_station"):
        tfl_status.fetch_journey(**locations)
    assert seen_urls == []
