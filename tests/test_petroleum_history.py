from pathlib import Path

from petroleum_history import load_history


CATALOG = Path(__file__).resolve().parents[1] / "petroleum_data" / "petroleum_history.json"


def test_togur_model_contours_use_exact_snapshot_ages():
    rows = [row for row in load_history(CATALOG) if row.place == "Усть-Тымская мегавпадина"]

    assert {row.contour_age for row in rows if row.formation.endswith("кероген II")} == {
        93.9, 89.8, 83.6, 61.6, 0,
    }
    assert {row.contour_age for row in rows if row.formation.endswith("кероген III")} == {
        89.8, 83.6, 61.6, 0,
    }
    assert sum(row.at_age(89.8) for row in rows) == 2
    assert not any(row.at_age(90) for row in rows)
    assert all(row.kind == "oil" for row in rows)


def test_bazhenov_extent_and_modern_maturity_are_distinct_observations():
    rows = [row for row in load_history(CATALOG)
            if row.formation.startswith("Баженовская свита ·")]
    depositional = [row for row in rows if row.kind == "source"]
    maturity = [row for row in rows if row.kind == "maturity"]

    assert len(depositional) == 1 and depositional[0].at_age(145)
    assert not depositional[0].at_age(0)
    assert len(maturity) == 2 and all(row.contour_age == 0 for row in maturity)
    assert any(row.holes for row in maturity)


def test_northern_bazhenov_gas_contours_use_published_slices_and_isolines():
    rows = {row.contour_age: row for row in load_history(CATALOG)
            if row.kind == "gas" and row.formation == "Баженовский горизонт · плотность генерации газа"}
    assert set(rows) == {110, 95, 85, 70, 60, 0}
    assert len(rows[110].outlines) == 2 and not rows[110].gas_density
    assert [line.minimum for line in rows[95].gas_density] == [150, 450]
    assert [line.minimum for line in rows[85].gas_density] == [150, 450, 900]
    for age in (70, 60, 0):
        assert [line.minimum for line in rows[age].gas_density] == [150, 450, 900, 1500]
    assert all(row.at_age(age) and not row.at_age(age + 1) for age, row in rows.items())
    assert len(set(row.outlines for row in rows.values())) == len(rows)
    assert rows[0].gas_density[0].holes


def test_south_kara_gas_window_ages_are_separate_from_generated_gas():
    rows = [row for row in load_history(CATALOG) if row.place.startswith("Южно-Карский бассейн · Южно-Карский очаг")]
    windows = {
        "Китербютский горизонт": {130, 110, 90, 70, 50, 0},
        "Лайдинский горизонт": {100, 90, 70, 50, 0},
        "Малышевский горизонт": {100, 90, 70, 50, 0},
    }
    for formation, ages in windows.items():
        series = [row for row in rows if row.kind == "gas_window" and row.formation == formation]
        assert {row.contour_age for row in series} == ages
        assert all(row.at_age(row.contour_age) and not row.at_age(80) for row in series)
        assert len(set(row.outlines for row in series)) == len(ages)
    gas = [row for row in rows if row.kind == "gas"]
    assert {row.formation for row in gas} == {*windows, "Альб-сеноманский комплекс"}
    assert len(gas) == 4 and all(row.contour_age == 0 for row in gas)


def test_gydan_has_its_own_present_day_gas_generation_contours():
    rows = [row for row in load_history(CATALOG) if row.place == "Север Западной Сибири · Гыданский очаг"]
    assert {row.formation for row in rows} == {
        "Левинский горизонт", "Китербютский горизонт", "Лайдинский горизонт", "Малышевский горизонт",
    }
    assert len(rows) == 4 and all(row.kind == "gas" and row.contour_age == 0 for row in rows)
    for row in rows:
        levels = [line.minimum for line in row.gas_density]
        assert levels == ([100, 200, 300, 900, 2400] if row.formation.startswith("Китербютский")
                          else [100, 200, 300, 900])


def test_active_kiterbyut_window_excludes_areas_that_have_left_it():
    series = [row for row in load_history(CATALOG) if row.formation == "Китербютский горизонт"]
    active = {row.contour_age: row for row in series if row.kind == "gas_window_active"}
    entered = {row.contour_age: row for row in series if row.kind == "gas_window"}
    assert set(active) == set(entered) == {130, 110, 90, 70, 50, 0}
    assert active[130].outlines == entered[130].outlines
    assert active[90].holes and active[0].outlines != entered[0].outlines
    assert all(not row.at_age(95) for row in active.values())


def test_bolshaya_kheta_uses_its_published_present_day_extents():
    rows = [row for row in load_history(CATALOG) if row.place.endswith("Большехетская мегасинеклиза") and row.outlines]
    assert len(rows) == 4
    assert {row.formation for row in rows} == {
        "Левинский горизонт", "Китербютский горизонт", "Лайдинский горизонт", "Малышевский горизонт",
    }
    assert all(row.kind == "gas" and row.contour_age == 0 and not row.at_age(60) for row in rows)
