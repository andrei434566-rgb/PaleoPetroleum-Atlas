"""Download USGS World Petroleum Assessment layers and their publication index."""
from __future__ import annotations

from datetime import date
import json
import os
from pathlib import Path
import tempfile
from urllib.parse import urlencode
from urllib.request import urlopen

BASE = (
    "https://services.arcgis.com/v01gqwM5QqNysAAi/ArcGIS/rest/services/"
    "World_Petroleum_Assessments/FeatureServer"
)
PROVINCE_FIELDS = "OBJECTID_1,PROVCODE,PROVNAME,ASSESSYEAR,ASSESSSTATUS"
PUBLICATION_FIELDS = "OBJECTID_1,PROVCODE,PUB_ID,TITLE,PUBLISHED_DATE,URL,PUB_TYPE,INCLUDE_WEB"
DATA = Path(__file__).resolve().parents[1] / "petroleum_data"


def query(layer, **params):
    with urlopen(f"{BASE}/{layer}/query?{urlencode(params)}", timeout=35) as response:
        payload = json.load(response)
    if "error" in payload:
        raise ValueError(f"USGS layer {layer}: {payload['error']}")
    return payload


def download_layer(layer, fields, *, polygons):
    ids = sorted(query(layer, f="json", where="1=1", returnIdsOnly="true")["objectIds"])
    if not ids:
        raise ValueError(f"USGS layer {layer} is empty")
    options = {"f": "geojson", "outSR": 4326, "geometryPrecision": 5} if polygons else {
        "f": "json", "returnGeometry": "false"
    }
    features = []
    key = "properties" if polygons else "attributes"
    for start in range(0, len(ids), 150):
        page = ids[start:start + 150]
        result = query(layer, outFields=fields, objectIds=",".join(map(str, page)), **options)
        received = result["features"]
        if sorted(item[key]["OBJECTID_1"] for item in received) != page:
            raise ValueError(f"USGS layer {layer} returned an incomplete page at {start}")
        if polygons and any((item["geometry"] or {}).get("type") not in ("Polygon", "MultiPolygon")
                            for item in received):
            raise ValueError(f"USGS layer {layer} contains missing or unsupported geometry")
        features.extend(received)
    return features


def write_json(path, content):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".part", delete=False) as file:
            temporary = Path(file.name)
            json.dump(content, file, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    DATA.mkdir(exist_ok=True)
    sources = [(1, "usgs_continuous.geojson"), (2, "usgs_conventional.geojson")]
    retrieved = date.today().isoformat()
    for layer, filename in sources:
        features = download_layer(layer, PROVINCE_FIELDS, polygons=True)
        write_json(DATA / filename, {"type": "FeatureCollection", "source": f"{BASE}/{layer}",
                                    "attribution": "U.S. Geological Survey", "retrieved": retrieved,
                                    "features": features})
        print(f"{filename}: {len(features)}", flush=True)
    rows = download_layer(3, PUBLICATION_FIELDS, polygons=False)
    write_json(DATA / "usgs_publications.json",
               {"source": f"{BASE}/3", "retrieved": retrieved, "rows": [row["attributes"] for row in rows]})
    print(f"usgs_publications.json: {len(rows)}", flush=True)


if __name__ == "__main__":
    main()
