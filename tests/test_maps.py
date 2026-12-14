"""maps: place lookup, routes, quickest-order planning and the tools, against canned servers."""

import itertools

import httpx
import pytest

from jarvis.maps.geo import MIN_GAP, Maps, MapsError, PlaceNotFoundError, best_order, format_minutes
from jarvis.tools.executor import ToolExecutor
from jarvis.tools.maps import register_maps
from jarvis.tools.registry import ToolRegistry
from jarvis.ui.text import is_clean

# four places on a line: a(0) b(10) c(3) d(7). the quickest open path from a is a, c, d, b.
POS = {"a": 0.0, "b": 10.0, "c": 3.0, "d": 7.0}


class Servers:
    def __init__(self):
        self.calls = []

    def __call__(self, request):
        url = str(request.url)
        self.calls.append(url)
        assert "jarvis" in request.headers["user-agent"]
        if "nominatim" in url:
            q = request.url.params["q"]
            if q == "nowhere":
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=[{"display_name": f"{q}, test city", "lat": "10.0", "lon": str(POS.get(q, 1.0))}])
        coords = url.split("/v1/driving/")[1].split("?")[0].replace("%2C", ",").replace("%3B", ";").split(";")
        xs = [float(c.split(",")[1 - 1]) for c in coords]  # longitude carries the position
        if "/table/" in url:
            return httpx.Response(200, json={"code": "Ok", "durations": [[abs(a - b) * 60 for b in xs] for a in xs]})
        legs = [{"distance": abs(a - b) * 1000, "duration": abs(a - b) * 60} for a, b in itertools.pairwise(xs)]
        return httpx.Response(200, json={"code": "Ok", "routes": [{"legs": legs}]})


def maps(servers=None):
    servers = servers or Servers()
    sleeps = []
    return Maps(httpx.Client(transport=httpx.MockTransport(servers)), sleep=sleeps.append), servers, sleeps


def test_best_order_is_exact_for_small_sets_and_respects_round_trips():
    xs = [POS[k] for k in "abcd"]
    matrix = [[abs(p - q) for q in xs] for p in xs]
    assert best_order(matrix) == [0, 2, 3, 1]
    assert best_order(matrix, round_trip=True)[0] == 0


def test_best_order_heuristic_is_good_for_many_stops():
    xs = [0, 9, 2, 7, 4, 5, 8, 1, 6, 3, 10, 12]  # eleven free stops: heuristic path
    matrix = [[abs(p - q) for q in xs] for p in xs]
    order = best_order(matrix)
    assert sorted(order) == list(range(len(xs))) and order[0] == 0
    assert sum(matrix[a][b] for a, b in itertools.pairwise(order)) <= 14  # the optimum is 12


def test_places_are_found_cached_and_spaced_out():
    m, servers, sleeps = maps()
    first = m.find("a")[0]
    assert first.name.startswith("a,") and first.lat == 10.0
    m.find("A ")  # same place: cached, no second request
    m.find("b")
    assert len([c for c in servers.calls if "nominatim" in c]) == 2
    assert sleeps and sleeps[0] <= MIN_GAP


def test_unknown_place_and_bad_replies_are_clear_errors():
    m, _, _ = maps()
    with pytest.raises(PlaceNotFoundError):
        m.find("nowhere")
    broken = Maps(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))), sleep=lambda s: None)
    with pytest.raises(MapsError):
        broken.find("a")
    with pytest.raises(PlaceNotFoundError):
        m.trip(["a"])


def test_a_plain_route_keeps_the_order_given():
    m, _, _ = maps()
    trip = m.trip(["a", "b", "c"])
    assert [p.name.split(",")[0] for p in trip.stops] == ["a", "b", "c"]
    assert trip.km == pytest.approx(10 + 7) and trip.minutes == pytest.approx(17)


def test_optimize_reorders_the_stops_after_the_start():
    m, _, _ = maps()
    trip = m.trip(["a", "b", "c", "d"], optimize=True)
    assert [p.name.split(",")[0] for p in trip.stops] == ["a", "c", "d", "b"]
    assert trip.km == pytest.approx(10)


def test_round_trip_returns_to_the_start():
    m, _, _ = maps()
    trip = m.trip(["a", "b", "c"], optimize=True, round_trip=True)
    assert trip.stops[0].name == trip.stops[-1].name and len(trip.legs) == 3


def test_the_mode_picks_the_matching_server_and_limits_hold():
    m, servers, _ = maps()
    m.trip(["a", "b"], mode="cycling")
    m.trip(["a", "b"], mode="walking")
    assert any("routed-bike" in c for c in servers.calls) and any("routed-foot" in c for c in servers.calls)
    with pytest.raises(MapsError):
        m.trip(["a", "b"], mode="flying")
    with pytest.raises(MapsError):
        m.trip([f"p{i}" for i in range(11)])


def test_unreachable_places_are_reported():
    def handler(request):
        if "nominatim" in str(request.url):
            return httpx.Response(200, json=[{"display_name": "x", "lat": "1", "lon": "1"}])
        return httpx.Response(200, json={"code": "NoRoute", "routes": []})
    m = Maps(httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None)
    with pytest.raises(MapsError):
        m.trip(["a", "b"])


def test_format_minutes():
    assert format_minutes(0.2) == "1 min" and format_minutes(135) == "2 h 15 min"


def test_tools_return_readable_text():
    m, _, _ = maps()
    run = ToolExecutor(register_maps(ToolRegistry(), m))
    found = run.run("place_find", {"query": "a"})
    assert found.ok and "test city" in found.output
    plan = run.run("route_plan", {"stops": "a | b | c | d", "optimize": True})
    assert plan.ok and "10.0 km" in plan.output and "google.com/maps" in plan.output
    assert "2. c" in plan.output and "4. b" in plan.output


def test_tool_failures_are_safe_messages():
    m, _, _ = maps()
    run = ToolExecutor(register_maps(ToolRegistry(), m))
    missing = run.run("route_plan", {"stops": "a | nowhere"})
    assert not missing.ok and "could not find" in missing.error and is_clean(missing.error)
    assert not run.run("route_plan", {"stops": "a", "mode": "teleport"}).ok
