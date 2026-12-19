"""USGS province definitions and published reference links."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from urllib.parse import urlsplit, urlunsplit

UNIT_LAYER = "usgs_west_siberia"
WORLD_LAYER = "usgs_world_provinces"
WORLD_RELEASE_URL = "https://doi.org/10.5066/P9RMSU2R"
WORLD_DISCOVERY_URL = "https://pubs.usgs.gov/of/1997/ofr-97-463/97463tbl1.html"
GOGET_URL = "https://globalenergymonitor.org/projects/global-oil-gas-extraction-tracker/"
GOGET_LICENSE = "https://creativecommons.org/licenses/by/4.0/"

USGS_PROGRAM_URL = "https://energy.usgs.gov/world-energy/"
USGS_LAYERS = {
    WORLD_LAYER: ("НГП мира · USGS", "KnownPetroleum"),
    "usgs_conventional": ("USGS · традиционные ресурсы", "Conventional"),
    UNIT_LAYER: ("USGS · Западная Сибирь, единицы оценки", "AssessmentUnit"),
    "usgs_continuous": ("USGS · нетрадиционные ресурсы", "Continuous"),
}


@dataclass(frozen=True)
class Publication:
    title: str
    year: int | None
    url: str


def load_publications(path):
    content = json.loads(path.read_text(encoding="utf-8-sig"))
    grouped = defaultdict(dict)
    rows = sorted(content["rows"], key=lambda row: row.get("PUBLISHED_DATE") or 0, reverse=True)
    for row in rows:
        code = row.get("PROVCODE")
        title = (row.get("TITLE") or "").strip()
        if not code or not title or row.get("INCLUDE_WEB") != 1:
            continue
        date = row.get("PUBLISHED_DATE")
        year = datetime.fromtimestamp(date / 1000, tz=timezone.utc).year if date is not None else None
        url = urlsplit((row.get("URL") or "").strip())
        href = ""
        if url.scheme in ("http", "https") and url.hostname and not url.username:
            if url.hostname == "dx.doi.org":
                href = urlunsplit(("https", "doi.org", url.path, url.query, ""))
            elif url.hostname.endswith(".usgs.gov"):
                href = urlunsplit(("https", url.netloc, url.path, url.query, url.fragment))
            else:
                href = url.geturl()
        grouped[code].setdefault(row["PUB_ID"], Publication(title, year, href))
    return {code: tuple(entries.values()) for code, entries in grouped.items()}
