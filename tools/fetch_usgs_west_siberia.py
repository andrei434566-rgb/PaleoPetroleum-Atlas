"""Build the West Siberian AU GeoJSON from the official USGS release P9PGOVUB."""
from __future__ import annotations

import argparse
from hashlib import md5
import json
from math import isclose, prod
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import urlopen

from openpyxl import load_workbook
from pyproj import CRS, Geod
import shapefile

from fetch_usgs_assessments import DATA, write_json

ITEM = "https://www.sciencebase.gov/catalog/item/62b5fb51d34e8f4977cbf05e?format=json"
RELEASE = "https://doi.org/10.5066/P9PGOVUB"
REPORT = "https://doi.org/10.3133/fs20223047"
SHAPE = "WestSIberian_CONV_AUs"
FORM = "Tbl_ConvContInput.xlsx"
SUMMARY_INPUT = "Tbl_FS_Conventional_Input.xlsx"
RESULTS = "Tbl_FS_Results.xlsx"
UNITS = {
    11740101: "Юг Западно-Сибирского бассейна",
    11740102: "Север Западно-Сибирского бассейна",
    11740103: "Южно-Карский шельф",
}
RISK_FIELDS = ("ChargeProb", "RocksProb", "TimingProb")
INPUT_FIELDS = ("NumberOilFlds", "NumberGasFlds", "SzOilFldsMMBO", "SzGasFldsBCFG")
QUANTILES = ("F95", "F50", "F5", "MN")
RESOURCE_FIELDS = ("OIL", "AG", "NAGAS", "AGL", "NAGL")
SOURCE_UNITS = {"OIL": "MMB", "AG": "BCF", "NAGAS": "BCF", "AGL": "MMB", "NAGL": "MMB"}
GEOD = Geod(ellps="WGS84")


def download_sources(directory):
    with urlopen(ITEM, timeout=30) as response:
        item = json.load(response)
    listed = item["files"] + [file for facet in item["facets"] for file in facet.get("files", ())]
    files = {file["name"]: file for file in listed}
    for name in (FORM, SUMMARY_INPUT, RESULTS, SHAPE + ".shp", SHAPE + ".shx",
                 SHAPE + ".dbf", SHAPE + ".prj", SHAPE + ".cpg"):
        file = files[name]
        url = file["url"]
        endpoint = urlsplit(url)
        if endpoint.scheme != "https" or endpoint.hostname != "www.sciencebase.gov":
            raise ValueError(f"Unexpected source: {url}")
        with urlopen(url, timeout=40) as response:
            content = response.read()
        if len(content) != file["size"] or md5(content).hexdigest() != file["checksum"]["value"]:
            raise ValueError(f"Download does not match the USGS manifest: {name}")
        (directory / name).write_bytes(content)


def sheet_index(path, sheet, id_column, *, full_units=False):
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = iter(workbook[sheet].values)
        headers = next(rows)
        result = {}
        for values in rows:
            row = dict(zip(headers, values))
            # The results workbook also includes separately allocated north-of-Arctic-Circle rows.
            if full_units and row["STATUS"] != "CURRENT":
                continue
            code = row[id_column]
            if code in result:
                raise ValueError(f"{path.name}: duplicate AU {code}")
            result[code] = row
        if result.keys() != UNITS.keys():
            raise ValueError(f"{path.name}: unexpected set of assessment units {sorted(result)}")
        return result
    finally:
        workbook.close()


def geojson_geometry(shape):
    geometry = shape.__geo_interface__
    if geometry["type"] == "Polygon":
        polygons = [geometry["coordinates"]]
    elif geometry["type"] == "MultiPolygon":
        polygons = geometry["coordinates"]
    else:
        raise ValueError("Expected a polygonal assessment unit")
    aligned = []
    for polygon in polygons:
        rings = []
        for i, ring in enumerate(polygon):
            lons, lats = zip(*ring)
            area, _ = GEOD.polygon_area_perimeter(lons, lats)
            # RFC 7946 exterior rings are counterclockwise and holes clockwise.
            rings.append(list(reversed(ring)) if (area > 0) != (i == 0) else ring)
        aligned.append(rings)
    return {"type": geometry["type"], "coordinates": aligned[0] if geometry["type"] == "Polygon" else aligned}


def build(directory):
    form = sheet_index(directory / FORM, "Qu_FilterByAU_ConvContInput", "AssessmentUnitNumber")
    inputs = sheet_index(directory / SUMMARY_INPUT, "Qu_FilterByAU_ConvInput", "AssessmentUnitNumber")
    results = sheet_index(directory / RESULTS, "Tbl_FS_Results", "ASSESSAREACODE", full_units=True)
    if not CRS.from_wkt((directory / (SHAPE + ".prj")).read_text()).equals(
            CRS.from_epsg(4326), ignore_axis_order=True):
        raise ValueError("Expected source geometry in WGS84")
    encoding = (directory / (SHAPE + ".cpg")).read_text().strip()
    features = {}
    with shapefile.Reader(str(directory / SHAPE), encoding=encoding) as reader:
        for record in reader.iterShapeRecords():
            attrs = record.record.as_dict()
            code = int(attrs["AUCODE"])
            if code != attrs["AUCODE"] or code not in UNITS or code in features:
                raise ValueError(f"Unknown or repeated shape ID: {attrs['AUCODE']}")
            rows = (form[code], inputs[code], results[code])
            if len({attrs["AUNAME"], rows[0]["AssessmentUnitName"], rows[1]["AssessmentUnitName"],
                    rows[2]["ASSESSAREANAME"]}) != 1:
                raise ValueError(f"Inconsistent assessment unit name for {code}")
            probability = prod(rows[0][key] for key in RISK_FIELDS)
            if any(not isclose(probability, value, abs_tol=1e-9) for value in (
                    rows[0]["AssessmentUnitProb"], rows[1]["AssessmentUnitProb"], rows[2]["PROB"])):
                raise ValueError(f"Inconsistent assessment probability for {code}")
            year = rows[2]["ASSESSYEAR"]
            if rows[0]["AssessDate"].year != year or int(attrs["PROVCODE"]) != 1174:
                raise ValueError(f"Inconsistent year or province for {code}")
            props = {name: attrs[name] for name in ("AUNAME", "PROVNAME", "TPSNAME")}
            props.update(AUCODE=code, PROVCODE="1174", NAME_RU=UNITS[code], ASSESSYEAR=year,
                         ASSESSSTATUS="AssessmentUnit", AssessmentUnitProb=rows[1]["AssessmentUnitProb"])
            for key in (*RISK_FIELDS, "AreaAssessmentUnitSqKm", "NumDiscAccumsGTMinSizeOil",
                        "NumDiscAccumsGTMinSizeGas"):
                props[key] = rows[0][key]
            for field in INPUT_FIELDS:
                for statistic in ("Min", "Med", "Max", "Mean"):
                    key = field + statistic
                    props[key] = rows[1][key]
            for field in RESOURCE_FIELDS:
                for quantile in QUANTILES:
                    key = f"{field}_{quantile}_{SOURCE_UNITS[field]}"
                    props[key] = rows[2][key]
            features[code] = {"type": "Feature", "id": code, "properties": props,
                              "geometry": geojson_geometry(record.shape)}
    if features.keys() != UNITS.keys():
        raise ValueError("The shapefile does not contain all assessment units")
    return {"type": "FeatureCollection", "source": RELEASE, "report": REPORT,
            "attribution": "U.S. Geological Survey", "license": "CC0-1.0",
            "field_sources": [SHAPE + ".shp", FORM, SUMMARY_INPUT, RESULTS],
            "features": [features[key] for key in sorted(features)]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, help="Use an already downloaded USGS release directory")
    args = parser.parse_args()
    if args.source_dir:
        collection = build(args.source_dir)
    else:
        with TemporaryDirectory(prefix="paleopetroleum-usgs-") as temp:
            directory = Path(temp)
            download_sources(directory)
            collection = build(directory)
    destination = DATA / "usgs_west_siberia.geojson"
    write_json(destination, collection)
    print(f"{destination}: {len(collection['features'])} assessment units")


if __name__ == "__main__":
    main()
