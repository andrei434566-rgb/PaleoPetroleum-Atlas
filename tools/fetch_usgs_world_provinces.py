"""Build the worldwide USGS province layer and join evidence of discoveries."""
from __future__ import annotations

import argparse
from hashlib import md5, sha256
import json
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import urlopen

import cv2
import numpy as np
from pyproj import CRS
import shapefile

from fetch_usgs_assessments import DATA, write_json

ITEM = "https://www.sciencebase.gov/catalog/item/60ad2fd7d34e4043c850edb3?format=json"
RELEASE = "https://doi.org/10.5066/P9RMSU2R"
RANK_FILE = Path(__file__).with_name("usgs_province_ranks.json")
FILES = ("WEP_PRVG.DBF", "WEP_PRVG.SHX", "WEP_PRVG.SHP", "WEP_PRVG.prj")
GOGET_FILE = "goget-map.json"
GOGET_SNAPSHOT = ("https://raw.githubusercontent.com/GlobalEnergyMonitor/goit-ggit-interim-maps/"
                  "a55fc701a794008811643e15ccf6b5c904170105/trackers/ggit-goget/goget_map_latest.geojson")
GOGET_SHA256 = "18419ceecae08e039d71722e7f441eebbbe5c320c17c0844868dcd166b5b0c89"


def download_sources(directory):
    with urlopen(ITEM, timeout=40) as response:
        item = json.load(response)
    files = {file["name"]: file for facet in item["facets"] for file in facet.get("files", ())}
    for name in FILES:
        file = files[name]
        endpoint = urlsplit(file["url"])
        if endpoint.scheme != "https" or endpoint.hostname != "www.sciencebase.gov":
            raise ValueError(f"Unexpected USGS file address: {endpoint.geturl()}")
        with urlopen(endpoint.geturl(), timeout=120) as response:
            content = response.read()
        checksum = file.get("checksum") or {}
        if (len(content) != file["size"] or
                checksum.get("type", "").lower() == "md5" and md5(content).hexdigest() != checksum["value"]):
            raise ValueError(f"Download does not match the USGS manifest: {name}")
        (directory / name).write_bytes(content)
    with urlopen(GOGET_SNAPSHOT, timeout=40) as response:
        (directory / GOGET_FILE).write_bytes(response.read())


def add_production_evidence(provinces, path):
    content = path.read_bytes()
    if sha256(content).hexdigest() != GOGET_SHA256:
        raise ValueError("Unexpected Global Energy Monitor snapshot")
    assets = {}
    for feature in json.loads(content)["features"]:
        props = feature["properties"]
        if props["LocationAccuracy"] != "exact" or feature["geometry"]["type"] != "Point":
            continue
        years = [int(props[f"Prod{fuel}Year"] or 0) for fuel in ("Oil", "Gas")
                 if isinstance(props[f"Prod{fuel}"], (int, float))
                 and isfinite(props[f"Prod{fuel}"]) and props[f"Prod{fuel}"] > 0]
        actual = [year for year in years if 1900 <= year <= 2026]
        if actual:
            assets[props["ProjectID"]] = (tuple(feature["geometry"]["coordinates"]), max(actual))
    positions = np.asarray([row[0] for row in assets.values()])
    matches = [set() for _ in assets]
    for code, feature in provinces.items():
        for polygon in feature["geometry"]["coordinates"]:
            exterior = np.asarray(polygon[0], dtype=np.float32)
            if np.any(np.abs(np.diff(exterior[:, 0])) >= 180):
                continue  # A planar containment test cannot assign an uncut antimeridian ring.
            minimum, maximum = exterior.min(axis=0), exterior.max(axis=0)
            candidates = np.flatnonzero(np.all((minimum < positions) & (positions < maximum), axis=1))
            if not len(candidates):
                continue
            holes = [np.asarray(ring, dtype=np.float32) for ring in polygon[1:]]
            for index in candidates:
                point = tuple(positions[index])
                # Leave points less than 0.005 degree from a boundary out of the crosswalk.
                if cv2.pointPolygonTest(exterior, point, True) > .005 and all(
                        cv2.pointPolygonTest(hole, point, True) < -.005 for hole in holes):
                    matches[index].add(code)
    for codes, (_, year) in zip(matches, assets.values()):
        if len(codes) == 1:
            props = provinces[next(iter(codes))]["properties"]
            props["GOGET_COUNT"] += 1
            props["GOGET_LAST_YEAR"] = max(props["GOGET_LAST_YEAR"] or 0, year)


def build(directory):
    ranks = json.loads(RANK_FILE.read_text(encoding="utf-8"))
    codes = ranks["province_codes_by_world_rank"]
    ranked = {code: rank for rank, code in enumerate(codes, 1)}
    if len(codes) != 406 or len(ranked) != len(codes):
        raise ValueError("Expected all 406 ranks from USGS OFR 97-463")
    if not CRS.from_wkt((directory / FILES[-1]).read_text()).equals(
            CRS.from_epsg(4326), ignore_axis_order=True):
        raise ValueError("Expected source geometry in WGS84")
    provinces = {}
    with shapefile.Reader(str(directory / "WEP_PRVG"), encoding="cp1252") as reader:
        for row in reader.iterShapeRecords():
            attrs = row.record.as_dict()
            if not attrs["REG"]:
                continue  # Ocean background, outside the provincial framework.
            code = attrs["CODE"]
            feature = provinces.setdefault(code, {
                "type": "Feature", "id": code,
                "properties": {"OBJECTID_1": code, "PROVCODE": str(code),
                               "PROVNAME": attrs["NAME"], "REGION": attrs["REG"],
                               "OFR97_RANK": ranked.get(code), "WPA2000_DISCOVERY": False,
                               "GOGET_COUNT": 0, "GOGET_LAST_YEAR": None},
                "geometry": {"type": "MultiPolygon", "coordinates": []},
            })
            if feature["properties"]["PROVNAME"] != attrs["NAME"]:
                raise ValueError(f"Conflicting province names for code {code}")
            if any(attrs[field] > 0 for field in ("KWN_PET", "KWN_OIL", "KWN_GAS", "KWN_NGL")):
                feature["properties"]["WPA2000_DISCOVERY"] = True
            geometry = row.shape.__geo_interface__
            polygons = (geometry["coordinates"],) if geometry["type"] == "Polygon" else geometry["coordinates"]
            for polygon in polygons:
                feature["geometry"]["coordinates"].append(
                    [[[round(lon, 6), round(lat, 6)] for lon, lat in ring] for ring in polygon])
    if set(ranked) - provinces.keys() or len(provinces) != 937:
        raise ValueError("The world GIS and rankings do not cover the expected province codes")
    add_production_evidence(provinces, directory / GOGET_FILE)
    for feature in provinces.values():
        props = feature["properties"]
        known = props["OFR97_RANK"] is not None or props["WPA2000_DISCOVERY"] or props["GOGET_COUNT"]
        props["ASSESSSTATUS"] = "KnownPetroleum" if known else None
    return {"type": "FeatureCollection", "source": RELEASE, "discovery_table": ranks["source"],
            "attribution": "U.S. Geological Survey (boundaries and historical evidence, CC0-1.0)",
            "production_source": {"attribution": "Global Energy Monitor, Global Oil and Gas Extraction Tracker",
                                  "scope": "Counts spatially joined to provinces after filtering exact locations and positive production",
                                  "url": GOGET_SNAPSHOT, "license": "https://creativecommons.org/licenses/by/4.0/"},
            "features": [provinces[code] for code in sorted(provinces)]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, help="Use already downloaded USGS sources")
    args = parser.parse_args()
    if args.source_dir:
        collection = build(args.source_dir)
    else:
        with TemporaryDirectory(prefix="paleopetroleum-usgs-") as temp:
            directory = Path(temp)
            download_sources(directory)
            collection = build(directory)
    destination = DATA / "usgs_world_provinces.geojson"
    write_json(destination, collection)
    features = collection["features"]
    known = sum(item["properties"]["ASSESSSTATUS"] == "KnownPetroleum" for item in features)
    print(f"{destination}: {len(features)} provinces, {known} with documented discoveries")


if __name__ == "__main__":
    main()
