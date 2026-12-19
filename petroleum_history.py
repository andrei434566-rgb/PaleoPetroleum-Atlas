"""Published source-rock ages and petroleum-system observations."""
from dataclasses import dataclass
import json

HISTORY_FILE = "petroleum_history.json"
ICS_URL = "https://stratigraphy.org/chart/"
CATEGORIES = {
    "source": ("Отложение НГМП", "#76dd9e"),
    "maturity": ("Созревание и зрелость", "#e5d18b"),
    "oil": ("Генерация нефти", "#ff9e58"),
    "gas": ("Генерация газа", "#84cfff"),
    "gas_window": ("Достижение глубинного газового окна", "#cfb6fc"),
    "gas_window_active": ("Породы в глубинном газовом окне", "#dd85f9"),
    "oil_expulsion": ("Экспульсия нефти", "#eb9bc0"),
}
# Representative ages for navigation. Filtering always uses each record's own bounds.
STOPS = (
    (700, "Криогений"), (580, "Эдиакарий"), (510, "Кембрий"),
    (470, "Ордовик"), (430, "Силур"), (370, "Девон"),
    (325, "Карбон"), (275, "Пермь"), (230, "Триас"), (151, "Юра"),
    (100, "Мел"), (50, "Палеоген"), (25, "Олигоцен"), (15, "Миоцен"),
    (4, "Плиоцен"), (1, "Четвертичный"), (0, "Современность"),
)


@dataclass(frozen=True)
class GasDensityContour:
    minimum: int  # million cubic metres per square kilometre
    outlines: tuple
    holes: tuple


@dataclass(frozen=True)
class Observation:
    place: str
    formation: str
    location: tuple
    precision: str
    kind: str
    older: float
    younger: float
    note: str
    source_title: str
    source_url: str
    outlines: tuple
    holes: tuple
    gas_density: tuple = ()

    @property
    def jump_age(self):
        return round((self.older + self.younger) / 2, 2)

    @property
    def contour_age(self):
        return self.older if self.outlines and self.older == self.younger else None

    def at_age(self, age):
        if self.older == self.younger:
            # Point events can also be found with the integer timeline slider.
            return age == self.older or (not self.outlines and age == round(self.older))
        return self.younger <= age <= self.older

    def age_text(self):
        def format_age(age):
            return f"{age:g}".replace(".", ",")
        if self.older == self.younger:
            return f"{format_age(self.older)} млн лет"
        return f"{format_age(self.older)}–{format_age(self.younger)} млн лет"


def _read_rings(record, place):
    outlines, holes = (tuple(tuple(tuple(point) for point in ring) for ring in record.get(key, ()))
                       for key in ("outlines", "holes"))
    if holes and not outlines:
        raise ValueError(f"Пустой внешний контур · {place}")
    for ring in (*outlines, *holes):
        if len(ring) < 4 or ring[0] != ring[-1] or any(
                len(p) != 2 or not (-180 <= p[0] <= 180 and -90 <= p[1] <= 90) for p in ring):
            raise ValueError(f"Некорректный полигон WGS84 · {place}")
    return outlines, holes


def load_history(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    sources = data["sources"]
    windows = data["windows"]
    observations = []
    for record in data["sites"]:
        loc = tuple(record["location"])
        if len(loc) != 2 or not (-180 <= loc[0] <= 180 and -90 <= loc[1] <= 90):
            raise ValueError(f"Координаты вне WGS84 · {record['place']}")
        outlines, holes = _read_rings(record, record["place"])
        gas_density = []
        for contour in record.get("gas_density", ()):
            minimum = contour["minimum"]
            contour_outlines, contour_holes = _read_rings(contour, record["place"])
            previous = gas_density[-1].minimum if gas_density else 0
            if type(minimum) is not int or minimum <= previous or not contour_outlines:
                raise ValueError(f"Некорректная изолиния плотности генерации газа · {record['place']}")
            gas_density.append(GasDensityContour(minimum, contour_outlines, contour_holes))
        for kind, dates, note, ref in record["events"]:
            source_title, url = sources[ref]
            if isinstance(dates, str):
                older, younger, stratigraphy = windows[dates]
                parts = [note, f"Интервал по стратиграфии · {stratigraphy}"]
                note = ". ".join(part.rstrip(".") for part in parts if part) + "."
            else:
                older, younger = dates
            if kind not in CATEGORIES or not (0 <= younger <= older <= 750):
                raise ValueError(f"Некорректный тип или возраст · {record['formation']}")
            if gas_density and (kind != "gas" or older != younger or not outlines):
                raise ValueError(f"Для изолиний необходим срез газогенерации · {record['formation']}")
            observations.append(Observation(
                record["place"], record["formation"], loc, record.get("precision", "Ориентир по бассейну"),
                kind, older, younger, note, source_title, url, outlines, holes, tuple(gas_density),
            ))
    if len(set(observations)) != len(observations):
        raise ValueError("В каталоге есть повторяющиеся записи")
    return tuple(sorted(observations, key=lambda item: (item.place, item.formation, -item.older)))
