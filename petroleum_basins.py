"""Worldwide sedimentary-basin catalog and lightweight globe geometry."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path

import numpy as np
from pyproj import Geod

from geo_layers import PolygonFeature

CATALOG_URL = (
    "https://services5.arcgis.com/33PZ8RasWNSHnkUG/ArcGIS/rest/services/"
    "Sedimentary_Basins_of_the_World/FeatureServer/0"
)
CATALOG_FILE = "cgg_basins.geojson"
CATALOG_CREDIT = "CGG Services (UK) Ltd · GeoVerse"
GEOD = Geod(ellps="WGS84")


def directions(coordinates):
    lon, lat = np.deg2rad(np.asarray(coordinates, dtype=np.float64)).T
    return np.column_stack((np.cos(lat)*np.cos(lon), np.cos(lat)*np.sin(lon), np.sin(lat)))


@dataclass
class Basin:
    object_id: int
    name: str
    attributes: dict
    center: tuple
    area: float
    rings: tuple

    @property
    def is_west_siberian(self):
        province = self.attributes.get("PROVINCE_NAME") or ""
        return province.casefold().strip() == "west siberia sag"

    @property
    def title(self):
        if "AUCODE" in self.attributes:
            return self.name
        west_siberian = self.is_west_siberian or self.attributes.get("PROVCODE") == "1174"
        return f"Западно-Сибирский · {self.name}" if west_siberian else self.name


def _read_part(polygon):
    area = 0.0
    rings = []
    for index, ring in enumerate(polygon):
        if ring and ring[0] == ring[-1]:
            ring = ring[:-1]
        if len(ring) < 3:
            continue
        coords = np.asarray(ring, dtype=float)[:, :2]
        if not np.all(np.isfinite(coords)) or np.any(np.abs(coords) > [180, 90]):
            raise ValueError("Каталог бассейнов должен быть в WGS84.")
        ring_area, _ = GEOD.polygon_area_perimeter(*coords.T)
        area += abs(ring_area) if index == 0 else -abs(ring_area)
        # Preserve the complete GIS geometries in the catalog on disk.
        indexes = np.linspace(0, len(coords), min(len(coords), 180), endpoint=False, dtype=int)
        rings.append(directions(coords[indexes]))
    return area, rings


def load_basins(path: Path, *, id_field="OBJECTID", name_field="BASIN_NAME"):
    collection = json.loads(path.read_text(encoding="utf-8-sig"))
    if collection.get("type") != "FeatureCollection":
        raise ValueError("Ожидается каталог GeoJSON FeatureCollection.")
    basins = []
    object_ids = set()
    for feature in collection["features"]:
        attrs = feature["properties"]
        geometry = feature["geometry"]
        polygons = geometry["coordinates"]
        if geometry["type"] == "Polygon":
            polygons = [polygons]
        elif geometry["type"] != "MultiPolygon":
            raise ValueError(f"Неполигональная геометрия в каталоге: {geometry['type']}")
        parts = [_read_part(polygon) for polygon in polygons]
        if not parts or not any(rings for _, rings in parts):
            raise ValueError("В каталоге найден бассейн без контура.")
        main = max(range(len(parts)), key=lambda index: parts[index][0])
        oid = attrs[id_field]
        if oid in object_ids:
            raise ValueError(f"Повтор идентификатора бассейна: {oid}")
        object_ids.add(oid)
        name = (attrs[name_field] or "").strip() or str(oid)
        center = PolygonFeature(name, [polygons[main][0]]).center
        basins.append(Basin(oid, name, attrs, center,
                            sum(area for area, _ in parts)/1_000_000,
                            tuple(ring for _, rings in parts for ring in rings)))
    return sorted(basins, key=lambda basin: basin.name.casefold())


class GlobeBasins:
    """Project the ring vertices in one batch per frame."""

    def __init__(self, basins, model):
        self.basins = basins
        self.model = model
        self.owner = []
        self.ring_ranges = []
        self.basin_ranges = {}
        start = 0
        for basin in basins:
            first = len(self.owner)
            for ring in basin.rings:
                self.owner.append(basin)
                self.ring_ranges.append((start, start+len(ring)))
                start += len(ring)
            self.basin_ranges[basin.object_id] = (first, len(self.owner))
        self.modern = np.concatenate([ring for basin in basins for ring in basin.rings]) if start else np.empty((0, 3))

    @lru_cache(maxsize=48)
    def _restored(self, age, object_id):
        begin, end = self.basin_ranges[object_id]
        start, stop = self.ring_ranges[begin][0], self.ring_ranges[end-1][1]
        plate = self.model.plate_id(*self.owner[begin].center)
        basis = [(0, 0), (90, 0), (0, 90)]
        rotation = directions([self.model.point(lon, lat, age, plate) for lon, lat in basis])
        return self.modern[start:stop] @ rotation, begin, end, start

    def projected(self, window, age, selected, cx, cy, radius, *, draw_all):
        if not self.owner:
            return
        if draw_all and age == 0:
            coordinates, begin, end, offset = self.modern, 0, len(self.owner), 0
        elif selected is not None:
            coordinates, begin, end, offset = self._restored(age, selected.object_id)
        else:
            return

        camera = directions([
            (window.globe.camera_lon+90, 0),
            (window.globe.camera_lon, window.globe.camera_lat-90),
            (window.globe.camera_lon, window.globe.camera_lat),
        ])
        screen = np.einsum("ij,kj->ik", coordinates, camera)
        screen[:, 0] = cx + radius*screen[:, 0]
        screen[:, 1] = cy + radius*screen[:, 1]
        for index in range(begin, end):
            start, stop = self.ring_ranges[index]
            vertices = screen[start-offset:stop-offset]
            if not np.any(vertices[:, 2] >= 0):
                continue
            if (np.all(vertices[:, 0] < 0) or np.all(vertices[:, 0] > window.globe.width())
                    or np.all(vertices[:, 1] < 0) or np.all(vertices[:, 1] > window.globe.height())):
                continue
            yield self.owner[index], vertices
