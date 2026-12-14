"""map tools: find a place and plan a route, optionally in the quickest order. read-only lookups
on free openstreetmap servers; only place names and coordinates leave the computer."""

from __future__ import annotations

from typing import Any

from jarvis.maps.geo import Maps, Trip, format_minutes, maps_link
from jarvis.tools.base import Param, Risk, Tool, ToolContext, ToolResult
from jarvis.tools.registry import ToolRegistry


def describe(trip: Trip) -> str:
    short = [p.name.split(",")[0] for p in trip.stops]
    lines = [f"route by {trip.mode}: {trip.km:.1f} km, {format_minutes(trip.minutes)} driving time"
             if trip.mode == "driving" else
             f"route by {trip.mode}: {trip.km:.1f} km, {format_minutes(trip.minutes)}"]
    lines.append(f"1. {short[0]} (start)")
    for i, leg in enumerate(trip.legs, start=2):
        lines.append(f"{i}. {short[i - 1]}  (+{leg.km:.1f} km, {format_minutes(leg.minutes)})")
    lines.append("open in google maps: " + maps_link(trip))
    return "\n".join(lines)


def register_maps(registry: ToolRegistry, maps: Maps) -> ToolRegistry:
    def place_find(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        places = maps.find(args["query"], 3)
        return ToolResult.success("\n".join(f"{p.name} ({p.lat:.5f}, {p.lon:.5f})" for p in places), places)

    def route_plan(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        stops = [s for s in args["stops"].split("|") if s.strip()]
        trip = maps.trip(stops, args["mode"], args["optimize"], args["round_trip"])
        return ToolResult.success(describe(trip), trip)

    registry.register(Tool("place_find", "look up a place or address on the map and give its coordinates.", place_find,
                           (Param("query", "string", "place name or address, with the city if possible"),),
                           Risk.READ, 30))
    registry.register(Tool(
        "route_plan",
        "plan a route through places. stops are separated by | and the first is the start. set optimize true to "
        "visit the other stops in the quickest order (up to 10 stops). set round_trip true to return to the start.",
        route_plan,
        (Param("stops", "string", "places separated by |, e.g. home, london | tesco, london | office, london"),
         Param("mode", "string", "how to travel", required=False, default="driving",
               enum=("driving", "cycling", "walking")),
         Param("optimize", "boolean", "reorder the stops for the shortest travel time", required=False, default=False),
         Param("round_trip", "boolean", "come back to the start", required=False, default=False)),
        Risk.READ, 120))
    return registry
