"""Deterministic city centroid coordinates computed from Twiggy Genie dataset (v1).

Used as fallback delivery coordinates for evaluation/test users who have not supplied
an explicit delivery address.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class CityCentroid:
    city: str
    lat: float
    lng: float


SUPPORTED_CITIES: dict[str, CityCentroid] = {
    "bengaluru": CityCentroid(city="Bengaluru", lat=12.9680, lng=77.5871),
    "mumbai": CityCentroid(city="Mumbai", lat=19.0590, lng=72.8782),
    "delhi": CityCentroid(city="Delhi", lat=28.6225, lng=77.2146),
    "hyderabad": CityCentroid(city="Hyderabad", lat=17.3892, lng=78.4804),
    "pune": CityCentroid(city="Pune", lat=18.5116, lng=73.8745),
    "chennai": CityCentroid(city="Chennai", lat=13.0689, lng=80.2747),
}


def get_city_centroid(city: str | None) -> CityCentroid | None:
    if not city:
        return None
    return SUPPORTED_CITIES.get(city.strip().lower())


def canonical_city_name(city: str | None) -> str | None:
    centroid = get_city_centroid(city)
    return centroid.city if centroid else (city.strip() if city and city.strip() else None)
