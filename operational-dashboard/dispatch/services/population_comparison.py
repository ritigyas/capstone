"""Consistent 500 m residential population screens for maps and reports."""

from functools import lru_cache
import json

from django.conf import settings

from dispatch.services.assessment import reported_impact
from dispatch.services.evaluation import benchmark_gap

DISTANCE_M = 500
LABEL = "Residents in or near flooding"
DEFINITION = "Inside the footprint or within 500 m"


def band_total(bands):
    return next((row["cumulative"] for row in bands if row["radius_m"] == DISTANCE_M), None)


def comparison(code, residents, scope):
    official = reported_impact(code)
    return {"label": LABEL, "definition": DEFINITION, "distance_m": DISTANCE_M,
            "residents": residents, "scope": scope, "official": official,
            "difference": benchmark_gap(residents, official["people"]) if official else None}


def reference_comparison(code, product):
    bands = product.get("population_impact", {}).get("bands", [])
    return comparison(code, band_total(bands), "reference")


@lru_cache(maxsize=8)
def read_raw_profiles(path, modified):
    return json.loads(path.read_text(encoding="utf-8"))


def raw_profile(event_id, district_code=None, model=None):
    path = settings.BASE_DIR / "outputs/assessments/raw-proximity-v1.json"
    try:
        profile = read_raw_profiles(path, path.stat().st_mtime_ns).get(str(event_id), {})
    except FileNotFoundError:
        return {}
    if district_code is not None and profile.get("district") != district_code:
        return {}
    if model is not None and profile.get("model") != model:
        return {}
    return profile
