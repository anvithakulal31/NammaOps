"""Google Maps & Places API integration with Haversine distance and clearly labelled Demo Mode."""

from __future__ import annotations

import math
from typing import Any

import requests

from config import Config


def is_google_maps_configured() -> bool:
    return bool(Config.GOOGLE_MAPS_API_KEY)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in kilometers."""
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(r * c, 2)


def fetch_external_nearby_places(
    latitude: float,
    longitude: float,
    keyword: str = "shop",
    radius_meters: int = 5000,
) -> dict[str, Any]:
    """Query Google Places API if configured; otherwise return clearly labelled Demo Mode external listings."""
    if is_google_maps_configured():
        try:
            resp = requests.get(
                "https://maps.googleapis.com/maps/api/place/nearbysearch/json",
                params={
                    "location": f"{latitude},{longitude}",
                    "radius": radius_meters,
                    "keyword": keyword,
                    "key": Config.GOOGLE_MAPS_API_KEY,
                },
                timeout=8,
            )
            data = resp.json()
            places = []
            for item in data.get("results", [])[:6]:
                loc = item.get("geometry", {}).get("location", {})
                p_lat = float(loc.get("lat", latitude))
                p_lng = float(loc.get("lng", longitude))
                places.append(
                    {
                        "place_id": item.get("place_id"),
                        "name": item.get("name"),
                        "address": item.get("vicinity", "Address via Google Places"),
                        "latitude": p_lat,
                        "longitude": p_lng,
                        "distance_km": haversine_km(latitude, longitude, p_lat, p_lng),
                        "avg_rating": item.get("rating", 4.0),
                        "opening_hours": "Open now" if item.get("opening_hours", {}).get("open_now") else "Check Google Maps",
                        "is_verified_inventory": False,
                        "inventory_source": "External Google Places Listing (Inventory not connected)",
                    }
                )
            return {"demo_mode": False, "source": "google_places_api", "places": places}
        except Exception as exc:
            return {"demo_mode": True, "source": "fallback_after_error", "error": str(exc), "places": _demo_external_places(latitude, longitude)}

    return {
        "demo_mode": True,
        "source": "demo_external_map_listings",
        "places": _demo_external_places(latitude, longitude),
    }


def _demo_external_places(latitude: float, longitude: float) -> list[dict[str, Any]]:
    """Sample external map listings clearly flagged as NOT connected to platform inventory."""
    samples = [
        {
            "place_id": "ext-demo-1",
            "name": "Metro General Store (External Listing)",
            "address": "Church Street, Bengaluru",
            "latitude": 12.9748,
            "longitude": 77.6042,
            "avg_rating": 4.1,
            "opening_hours": "09:00 AM - 09:00 PM",
        },
        {
            "place_id": "ext-demo-2",
            "name": "City Book Corner (External Listing)",
            "address": "Residency Road, Bengaluru",
            "latitude": 12.9695,
            "longitude": 77.6011,
            "avg_rating": 4.0,
            "opening_hours": "10:00 AM - 08:30 PM",
        },
    ]
    for s in samples:
        s["distance_km"] = haversine_km(latitude, longitude, s["latitude"], s["longitude"])
        s["is_verified_inventory"] = False
        s["inventory_source"] = "External Map Listing (Demo Mode - Inventory not connected)"
    return samples
