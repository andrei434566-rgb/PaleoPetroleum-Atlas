import json
from math import inf

import pytest

from petroleum_model import Scenario, load_assessments, save_assessments


def test_assessment_export_preserves_sources_and_distinguishes_zero_from_missing(tmp_path):
    path = tmp_path / "site" / "assessments.json"
    cases = {
        708: ("Геологический отчёт · 2024", Scenario(
            {"oil_window": [(140, 0.0), (150, 90.0)]},
            80.0, 10.0, 160, {"primary": ((65.0, 56.0), (65.3, 56.2))})),
        709: ("Описание скважины", Scenario({}, None, None, None, {})),
        710: ("Отсутствует в текущем каталоге", Scenario({}, 0.0, None, None, {})),
    }
    save_assessments(path, cases, layer="oil", age=140, basin_ids={708, 709})

    assert load_assessments(path) == cases
    assert json.loads(path.read_text(encoding="utf-8"))["slice"] == {
        "layer": "oil",
        "age_ma": 140,
        "results": [
            {"object_id": 708, "score_0_to_100": 0.0, "available_inputs": 2, "total_inputs": 2},
            {"object_id": 709, "score_0_to_100": None, "available_inputs": 0, "total_inputs": 2},
        ],
    }


def test_failed_assessment_write_keeps_existing_file(tmp_path):
    path = tmp_path / "assessments.json"
    valid = {42: ("Источник", Scenario({}, 20.0, None, None, {}))}
    save_assessments(path, valid)
    before = path.read_bytes()

    with pytest.raises(ValueError):
        save_assessments(
            path, {42: ("Источник", Scenario({}, inf, None, None, {}))}, layer="oil", age=0
        )

    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]
    assert load_assessments(path, {42}) == valid
    with pytest.raises(ValueError, match="42"):
        load_assessments(path, {43})
