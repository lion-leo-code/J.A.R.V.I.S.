"""finding places and routes with free openstreetmap services: nominatim for place names and the
fossgis osrm servers for routes. no account or key. the public servers ask for a clear user agent,
at most one request a second and caching, so this does all three. place names and coordinates
are sent to those servers; nothing else about the user is."""

from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from jarvis.core.errors import ErrorCategory, JarvisError
from jarvis.core.lazyhttp import LazyClient

NOMINATIM = "https://nominatim.openstreetmap.org/search"
ROUTER = "https://routing.openstreetmap.de"
USER_AGENT = "jarvis-personal-assistant/0.0.1 (desktop app; one user)"
PROFILES = {"driving": "routed-car", "cycling": "routed-bike", "walking": "routed-foot"}
MAX_STOPS = 10
MIN_GAP = 1.1  # seconds between nominatim requests (their limit is one a second)
EXACT_LIMIT = 8  # up to this many free stops are ordered by trying every order


class MapsError(JarvisError):
    code = "maps.error"
    category = ErrorCategory.TRANSIENT
    user_message = "the map service did not answer. try again in a moment."


class PlaceNotFoundError(JarvisError):
    code = "maps.not_found"
    category = ErrorCategory.INPUT
    user_message = "i could not find that place. try a fuller address or add the city."


@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lon: float


@dataclass(frozen=True)
class Leg:
    km: float
    minutes: float


@dataclass(frozen=True)
class Trip:
    stops: tuple[Place, ...]
    legs: tuple[Leg, ...]
    mode: str

    @property
    def km(self) -> float:
        return sum(leg.km for leg in self.legs)

    @property
    def minutes(self) -> float:
        return sum(leg.minutes for leg in self.legs)


class Maps:
    def __init__(self, http: httpx.Client | None = None, router: str = ROUTER, sleep=time.sleep) -> None:
        self._http = http or LazyClient(lambda: httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}))
        self._router = router.rstrip("/")
        self._sleep = sleep
        self._cache: dict[str, list[Place]] = {}
        self._lock = threading.Lock()
        self._last = 0.0

    # -- places ------------------------------------------------------------------------

    def find(self, query: str, limit: int = 3) -> list[Place]:
        key = " ".join(query.lower().split())
        if not key:
            raise PlaceNotFoundError()
        with self._lock:  # one lookup at a time, spaced out, and remembered
            if key in self._cache:
                return self._cache[key][:limit]
            wait = MIN_GAP - (time.monotonic() - self._last)
            if wait > 0:
                self._sleep(wait)
            try:
                response = self._http.get(NOMINATIM, params={"q": query, "format": "jsonv2", "limit": 5},
                                          headers={"User-Agent": USER_AGENT})
            except httpx.HTTPError as exc:
                raise MapsError("place lookup failed") from exc
            finally:
                self._last = time.monotonic()
            if response.status_code != 200:
                raise MapsError(f"place lookup status {response.status_code}")
            try:
                rows = response.json()
                places = [Place(str(r["display_name"]), float(r["lat"]), float(r["lon"])) for r in rows]
            except (ValueError, KeyError, TypeError) as exc:
                raise MapsError("place lookup reply was unreadable") from exc
            if len(self._cache) > 200:
                self._cache.clear()
            self._cache[key] = places
        if not places:
            raise PlaceNotFoundError(query[:80])
        return places[:limit]

    # -- routes ------------------------------------------------------------------------

    def trip(self, stops: list[str], mode: str = "driving", optimize: bool = False, round_trip: bool = False) -> Trip:
        """a route through the named stops. the first is the start. with `optimize`, the other stops are
        visited in the quickest order; with `round_trip` the route comes back to the start."""
        if mode not in PROFILES:
            raise MapsError(f"unknown mode {mode}")
        names = [s.strip() for s in stops if s.strip()]
        if len(names) < 2:
            raise PlaceNotFoundError("a route needs at least a start and one stop")
        if len(names) > MAX_STOPS:
            raise MapsError(f"at most {MAX_STOPS} stops")
        places = [self.find(n, 1)[0] for n in names]
        if optimize and len(places) > 2:
            matrix = self._durations(places, mode)
            order = best_order(matrix, round_trip)
            places = [places[i] for i in order]
        if round_trip:
            places = [*places, places[0]]
        return Trip(tuple(places), tuple(self._legs(places, mode)), mode)

    def _url(self, mode: str, service: str, places: list[Place]) -> str:
        coords = ";".join(f"{p.lon:.6f},{p.lat:.6f}" for p in places)
        return f"{self._router}/{PROFILES[mode]}/{service}/v1/driving/{quote(coords, safe=',;')}"

    def _get(self, url: str, params: dict) -> dict:
        try:
            response = self._http.get(url, params=params, headers={"User-Agent": USER_AGENT})
        except httpx.HTTPError as exc:
            raise MapsError("route lookup failed") from exc
        if response.status_code != 200:
            raise MapsError(f"route lookup status {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise MapsError("route reply was unreadable") from exc

    def _durations(self, places: list[Place], mode: str) -> list[list[float]]:
        data = self._get(self._url(mode, "table", places), {"annotations": "duration"})
        matrix = data.get("durations")
        if data.get("code") != "Ok" or not matrix or any(v is None for row in matrix for v in row):
            raise MapsError("no route between some of those places")
        return matrix

    def _legs(self, places: list[Place], mode: str) -> list[Leg]:
        data = self._get(self._url(mode, "route", places), {"overview": "false", "steps": "false"})
        routes = data.get("routes") or []
        if data.get("code") != "Ok" or not routes:
            raise MapsError("no route between those places")
        return [Leg(float(leg["distance"]) / 1000.0, float(leg["duration"]) / 60.0) for leg in routes[0].get("legs", [])]


def best_order(matrix: list[list[float]], round_trip: bool = False) -> list[int]:
    """the quickest order to visit every place, starting at place 0. exact for small sets, a good
    heuristic (nearest neighbour then 2-opt) for larger ones."""
    n = len(matrix)

    def cost(order: list[int]) -> float:
        total = sum(matrix[a][b] for a, b in itertools.pairwise(order))
        return total + (matrix[order[-1]][0] if round_trip else 0.0)

    rest = range(1, n)
    if n - 1 <= EXACT_LIMIT:
        return min(([0, *p] for p in itertools.permutations(rest)), key=cost)
    order, left = [0], set(rest)
    while left:
        nearest = min(left, key=lambda j: matrix[order[-1]][j])
        order.append(nearest)
        left.remove(nearest)
    improved = True
    while improved:
        improved = False
        for i in range(1, n - 1):
            for j in range(i + 1, n):
                candidate = order[:i] + order[i:j + 1][::-1] + order[j + 1:]
                if cost(candidate) + 1e-9 < cost(order):
                    order, improved = candidate, True
    return order


def format_minutes(minutes: float) -> str:
    total = max(1, round(minutes))
    hours, mins = divmod(total, 60)
    return f"{hours} h {mins} min" if hours else f"{mins} min"


def maps_link(trip: Trip) -> str:
    """a google maps directions link for the same route. it only opens a page; no key or api is used."""
    names = [quote(p.name.split(",")[0] + f" {p.lat:.5f},{p.lon:.5f}", safe="") for p in trip.stops]
    mode = {"driving": "driving", "cycling": "bicycling", "walking": "walking"}[trip.mode]
    link = f"https://www.google.com/maps/dir/?api=1&origin={names[0]}&destination={names[-1]}&travelmode={mode}"
    if len(names) > 2:
        link += "&waypoints=" + "%7C".join(names[1:-1])
    return link
