"""Time-dependent petroleum-system screening with explicit missing inputs."""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

SLICES = (
    (520, "Кембрий"), (470, "Ордовик"), (430, "Силур"), (380, "Девон"),
    (320, "Карбон"), (260, "Пермь"), (220, "Триас"), (160, "Юра"),
    (150, "Поздняя юра"), (130, "Ранний мел"), (80, "Поздний мел"),
    (40, "Палеоген"), (10, "Неоген"), (0, "Современность"),
)
LAYERS = {
    "basins": "Осадочные бассейны",
    "organic": "Накопление органики",
    "oil": "Генерация нефти",
    "gas": "Генерация газа",
    "primary": "Первичная миграция",
    "secondary": "Вторичная миграция",
    "accumulation": "Аккумуляция и сохранность",
    "prospect": "Современная перспективность",
}
WEIGHTS = {
    "charge": .25, "reservoir": .20, "seal": .15, "trap": .15,
    "tectonics": .10, "thermal": .10, "geochemistry": .05,
}
INPUTS = (
    "organic", "oil_window", "gas_window", "expulsion", "carrier",
    "reservoir", "seal", "trap", "retention", "tectonics", "thermal", "geochemistry",
)


def _score(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
        raise ValueError("Показатель должен быть числом от 0 до 100 или null.")
    return float(value)


def _series_value(knots, age):
    ages = [knot[0] for knot in knots]
    index = bisect_left(ages, age)
    if index < len(ages) and ages[index] == age:
        return knots[index][1]
    if index == 0 or index == len(ages):
        return None
    (young, low), (old, high) = knots[index-1:index+1]
    if low is None or high is None:
        return None
    return low + (high-low) * (age-young) / (old-young)


def _gate(*values):
    if 0 in values:
        return 0.0
    if None in values:
        return None
    return math.prod(value / 100 for value in values) * 100


def _strongest_phase(oil, gas):
    if oil == 100 or gas == 100:
        return 100.0
    return None if oil is None or gas is None else max(oil, gas)


@dataclass(frozen=True)
class Assessment:
    value: float | None
    known: int
    total: int


@dataclass(frozen=True)
class Scenario:
    series: dict
    source_capacity: float | None
    charge_history: float | None
    trap_ready_ma: float | None
    paths: dict

    def evaluate(self, layer, age):
        values = {name: _series_value(self.series.get(name, ()), age) for name in INPUTS}
        oil = _gate(self.source_capacity, values["oil_window"])
        gas = _gate(self.source_capacity, values["gas_window"])
        charge = _strongest_phase(oil, gas)
        trap_ready = None if self.trap_ready_ma is None else (
            0 if age > self.trap_ready_ma else values["trap"])

        if layer == "prospect":
            factors = dict(values, charge=self.charge_history, trap=trap_ready)
            inputs = [factors[name] for name in WEIGHTS]
            mandatory = ("charge", "reservoir", "seal", "trap")
            if age != 0:
                value = None
            elif 0 in [factors[name] for name in mandatory]:
                value = 0.0
            elif None in inputs or values["retention"] is None:
                value = None
            else:
                weighted = sum(factors[name] * weight for name, weight in WEIGHTS.items())
                value = _gate(weighted, values["retention"])
            inputs.append(values["retention"])
        else:
            inputs = {
                "organic": (values["organic"],),
                "oil": (self.source_capacity, values["oil_window"]),
                "gas": (self.source_capacity, values["gas_window"]),
                "primary": (charge, values["expulsion"]),
                "secondary": (charge, values["expulsion"], values["carrier"]),
                "accumulation": (self.charge_history if age == 0 else charge,
                                 values["expulsion"], values["carrier"], trap_ready,
                                 values["reservoir"], values["seal"], values["retention"]),
            }.get(layer, ())
            value = _gate(*inputs) if inputs else None
        return Assessment(value, sum(item is not None for item in inputs), len(inputs))


@dataclass(frozen=True)
class Study:
    name: str
    location: tuple
    source: str
    events: tuple
    observations: dict
    scenario: Scenario
    source_rocks: tuple = ()


def _coord(value):
    lon, lat = value
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("Координаты исследования должны быть в WGS84.")
    return lon, lat


def _load_scenario(scenario):
    series = {}
    for name, items in scenario["series"].items():
        if name not in INPUTS:
            raise ValueError(f"Неизвестный показатель: {name}")
        knots = sorted((float(age), _score(value)) for age, value in items)
        if any(not 0 <= age <= 750 for age, _ in knots) or len(dict(knots)) != len(knots):
            raise ValueError(f"Некорректные или повторные возрасты для {name}.")
        series[name] = knots
    trap = scenario.get("trap_ready_ma")
    if trap is not None and not 0 <= trap <= 750:
        raise ValueError("Возраст ловушки должен быть в пределах 0–750 млн лет.")
    routes = {mode: tuple(map(_coord, points)) for mode, points in scenario.get("paths", {}).items()}
    return Scenario(series, _score(scenario.get("source_capacity")),
                    _score(scenario.get("charge_history")), trap, routes)


def load_study(path: Path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return Study(data["name"], _coord(data["location"]), data["source"],
                 tuple(data["events"]), data["observations"], _load_scenario(data["scenario"]),
                 tuple(data.get("source_rocks", ())))


def load_assessments(path, basin_ids=None):
    records = json.loads(path.read_text(encoding="utf-8-sig"))
    assessments = {}
    for record in records["basins"]:
        oid = record["object_id"]
        source = record["source"].strip()
        if type(oid) is not int or oid < 1 or oid in assessments:
            raise ValueError(f"Некорректный или повторный идентификатор CGG: {oid}.")
        if basin_ids is not None and oid not in basin_ids:
            raise ValueError(f"Неизвестный идентификатор CGG: {oid}.")
        if not source:
            raise ValueError(f"Укажите источник для бассейна CGG {oid}.")
        assessments[oid] = (source, _load_scenario(record["scenario"]))
    if not assessments:
        raise ValueError("Файл оценок не содержит бассейнов.")
    return assessments


def save_assessments(path: Path, assessments, *, layer=None, age=None, basin_ids=None):
    """Save portable scenarios, optionally including evaluated scores for one layer and age."""
    document = {
        "schema_version": 1,
        "basins": [{"object_id": oid, "source": source, "scenario": asdict(scenario)}
                   for oid, (source, scenario) in sorted(assessments.items())],
    }
    if layer is not None:
        if layer not in LAYERS or layer == "basins":
            raise ValueError("Выберите расчётный слой.")
        if age is None or not math.isfinite(age) or not 0 <= age <= 750:
            raise ValueError("Возраст среза должен быть в диапазоне 0–750 млн лет.")
        results = []
        for oid, (_, scenario) in sorted(assessments.items()):
            if basin_ids is not None and oid not in basin_ids:
                continue
            result = scenario.evaluate(layer, age)
            results.append({"object_id": oid, "score_0_to_100": result.value,
                            "available_inputs": result.known, "total_inputs": result.total})
        document["slice"] = {"layer": layer, "age_ma": age, "results": results}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".tmp",
                                dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(document, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
