"""Fetch the complete public CGG catalog into a local GeoJSON cache."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from petroleum_basins import CATALOG_CREDIT, CATALOG_FILE, CATALOG_URL, load_basins


def query(**params):
    url = CATALOG_URL + "/query?" + urlencode(params)
    with urlopen(url, timeout=45) as response:
        data = json.load(response)
    if "error" in data:
        raise RuntimeError(f"Ошибка ArcGIS: {data['error']}")
    return data


def download(destination):
    ids = sorted(query(f="json", where="1=1", returnIdsOnly="true")["objectIds"])
    if not ids:
        raise RuntimeError("Сервис CGG вернул пустой каталог.")
    features = []
    for start in range(0, len(ids), 200):
        batch = ids[start:start+200]
        collection = query(f="geojson", objectIds=",".join(map(str, batch)),
                           outFields="*", outSR=4326, geometryPrecision=6)
        records = collection["features"]
        if sorted(item["properties"]["OBJECTID"] for item in records) != batch:
            raise RuntimeError(f"Неполный ответ ArcGIS для группы {start // 200 + 1}.")
        features.extend(records)
    collection = {"type": "FeatureCollection", "source": CATALOG_URL,
                  "attribution": CATALOG_CREDIT, "features": features}
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".part", dir=destination.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(collection, stream, ensure_ascii=False, separators=(",", ":"))
        load_basins(temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return len(features)


if __name__ == "__main__":
    output = ROOT / "petroleum_data" / CATALOG_FILE
    count = download(output)
    print(f"CGG: {count} объектов. {output}")
