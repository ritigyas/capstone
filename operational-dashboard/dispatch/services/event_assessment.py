import gzip
import json

from django.conf import settings


def load_event_assessment(district_code):
    if district_code not in {"ASR2025", "GSP2025"}:
        return None
    path = settings.BASE_DIR / "data/event_assessment" / f"{district_code}.json.gz"
    try:
        with gzip.open(path, "rt", encoding="utf-8") as source:
            return json.load(source)
    except FileNotFoundError:
        return None
