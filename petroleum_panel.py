"""Desktop controls and overlays for PaleoPetroleum Atlas."""
from __future__ import annotations

from html import escape
import math
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QDesktopServices, QFont, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QScrollArea, QTextBrowser, QVBoxLayout, QWidget,
)

from petroleum_basins import CATALOG_CREDIT, CATALOG_FILE, CATALOG_URL, GlobeBasins, load_basins
from petroleum_model import LAYERS, SLICES, load_assessments, load_study, save_assessments
from petroleum_units import AssessmentComparisonDialog, AssessmentUnitDialog, RELEASE_URL
from petroleum_usgs import (
    GOGET_LICENSE, GOGET_URL, UNIT_LAYER, USGS_LAYERS, USGS_PROGRAM_URL, WORLD_DISCOVERY_URL, WORLD_LAYER,
    WORLD_RELEASE_URL, load_publications,
)
from runtime_paths import app_data_dir

ACCENT = "#63dded"
EMPHASIS = "#ffd773"
NO_DATA = "#94a5b0"
SCORE_COLORS = ("#bfcfea", "#f5c560", "#e686f3")
GROUPS = {
    "Divergent Basin": ("Дивергентные", "#a6f0c5"),
    "Convergent (Ocean-Continent) Basin": ("Океан — континент", "#84ccff"),
    "Convergent (Continent-Continent) Basin": ("Континент — континент", "#ffc883"),
    "Convergent (Ocean-Ocean) Basin": ("Океан — океан", "#b8a9ff"),
    "Wrench Basin": ("Сдвиговые", "#edaae8"),
}
USGS_MARKED = "#63dded"
CGG_COMPARISON = "#8bb583"
ROUTE_ZOOM = 12.0
CALCULATION_LAYERS = LAYERS.keys() - {"basins"}


def swatch(color):
    return f'<span style="color:{color}">●</span>'


def score_color(value):
    if value is None:
        return NO_DATA
    rounded = round(value)
    return SCORE_COLORS[0 if rounded < 35 else 1 if rounded < 70 else 2]


def show_age(age):
    return f"{age:g}".replace(".", ",")


class PetroleumPanel(QScrollArea):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.data_directory = window.directory / "petroleum_data"
        self.local_directory = app_data_dir() / "petroleum_data"
        self.study = load_study(self.data_directory / "chkalov.json")
        try:
            basins = load_basins(self._data_path(CATALOG_FILE))
            self.catalog_error = ""
        except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
            basins = []
            self.catalog_error = str(error)
        self.by_id = {basin.object_id: basin for basin in basins}
        self.geometry = GlobeBasins(basins, window.model)
        self.catalog_key = "cgg"
        self.catalogs = {"cgg": (self.geometry, self.by_id, self.catalog_error)}
        self.publications = None
        self.publication_error = ""
        self.hit_regions = []
        self.assessment_path = self.local_directory / "user_assessments.json"
        self.assessments = {}
        self.assessment_error = ""
        self._displayed_age = None
        self.study_visible = False
        self._restore_assessments()
        self._build()
        self._update_assessment_controls()
        self._filter()

    def _data_path(self, name):
        local = self.local_directory / name
        return local if local.is_file() else self.data_directory / name

    def _load_usgs(self, key):
        if key not in self.catalogs:
            failure = ""
            try:
                fields = ("AUCODE", "NAME_RU") if key == UNIT_LAYER else ("OBJECTID_1", "PROVNAME")
                basins = load_basins(self._data_path(f"{key}.geojson"),
                                     id_field=fields[0], name_field=fields[1])
            except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
                basins = []
                failure = str(error)
            self.catalogs[key] = (GlobeBasins(basins, self.window.model),
                                  {basin.object_id: basin for basin in basins}, failure)
        if self.publications is None:
            try:
                self.publications = load_publications(self._data_path("usgs_publications.json"))
            except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
                self.publications = {}
                self.publication_error = str(error)

    def _build(self):
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        contents = QWidget()
        contents.setObjectName("petroleumPanel")
        self.setWidget(contents)
        layout = QVBoxLayout(contents)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(7)
        self.caption = QLabel("Мировой каталог")
        self.caption.setStyleSheet(f"color:{ACCENT}; font-size:13pt; font-weight:600;")
        layout.addWidget(self.caption)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.layer = QComboBox()
        self.layer.setAccessibleName("Геологический слой")
        self.layer.addItem(LAYERS["basins"], "basins")
        for key, (title, _) in USGS_LAYERS.items():
            self.layer.addItem(title, key)
        for key, title in LAYERS.items():
            if key != "basins":
                self.layer.addItem(title, key)
        self.layer.currentIndexChanged.connect(self._change_layer)
        layout.addWidget(self.layer)

        self.epoch = QComboBox()
        self.epoch.setAccessibleName("Временной срез")
        self.epoch.addItem("Выбрать геологический срез", None)
        for age, title in SLICES:
            self.epoch.addItem(f"{title} · {age} млн лет", age)
        self.epoch.activated.connect(self._change_epoch)
        layout.addWidget(self.epoch)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Бассейн, регион, тектонический тип")
        self.search.setAccessibleName("Поиск бассейнов")
        self.search.textChanged.connect(self._filter)
        layout.addWidget(self.search)

        self.listing = QListWidget()
        self.listing.setAccessibleName("Осадочные бассейны")
        self.listing.setMinimumHeight(104)
        self.listing.setMaximumHeight(142)
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.listing.setTextElideMode(Qt.ElideRight)
        self.listing.currentItemChanged.connect(self._selection_changed)
        self.listing.itemActivated.connect(lambda _item: self._focus_basin())
        layout.addWidget(self.listing)

        self.focus = QPushButton("Показать выбранный бассейн")
        self.focus.clicked.connect(self._focus_basin)
        self.focus.setEnabled(False)
        layout.addWidget(self.focus)
        self.paleo = QCheckBox("Перенести контур по модели плит")
        self.paleo.setToolTip("Переносится современный контур целиком по опорной плите. "
                              "Возраст формирования и изменение границ неизвестны.")
        self.paleo.toggled.connect(self._refresh)
        layout.addWidget(self.paleo)
        self.show_cgg = QCheckBox("Наложить границы CGG")
        self.show_cgg.toggled.connect(self._refresh)
        self.show_cgg.hide()
        layout.addWidget(self.show_cgg)
        self.known_only = QCheckBox("Только провинции с подтверждёнными открытиями")
        self.known_only.setChecked(True)
        self.known_only.toggled.connect(self._filter)
        self.known_only.hide()
        layout.addWidget(self.known_only)
        self.compare_units_button = QPushButton("Сравнить оценочные единицы")
        self.compare_units_button.clicked.connect(self._compare_units)
        self.compare_units_button.hide()
        layout.addWidget(self.compare_units_button)

        self.passport = QLabel()
        self.passport.setWordWrap(True)
        self.passport.setTextFormat(Qt.RichText)
        self.passport.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.passport.setOpenExternalLinks(True)
        layout.addWidget(self.passport)
        self.publications_button = QPushButton("Публикации USGS")
        self.publications_button.clicked.connect(self._show_publications)
        self.publications_button.hide()
        layout.addWidget(self.publications_button)
        self.unit_assessment_button = QPushButton("Входы и результаты USGS")
        self.unit_assessment_button.clicked.connect(self._show_unit_assessment)
        self.unit_assessment_button.hide()
        layout.addWidget(self.unit_assessment_button)

        import_button = QPushButton("Загрузить оценки бассейнов")
        import_button.setToolTip("Загрузить активный набор оценок и сохранить локальную копию.")
        import_button.clicked.connect(self._import_assessments)
        layout.addWidget(import_button)
        self.export_assessments_button = QPushButton("Сохранить оценки в JSON…")
        self.export_assessments_button.clicked.connect(self._export_assessments)
        layout.addWidget(self.export_assessments_button)
        self.assessment_status = QLabel()
        self.assessment_status.setWordWrap(True)
        layout.addWidget(self.assessment_status)
        study_button = QPushButton("Открыть Чкаловский пример")
        study_button.clicked.connect(self._open_study)
        layout.addWidget(study_button)
        event_button = QPushButton("События нефтегазовой системы")
        event_button.clicked.connect(self._show_events)
        layout.addWidget(event_button)

        self.demo = QCheckBox("Показать учебный расчёт")
        self.demo.setToolTip("Условные входные баллы и условные стрелки для Чкаловского примера.")
        self.demo.toggled.connect(self._change_demo)
        layout.addWidget(self.demo)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.RichText)
        self.details.setOpenExternalLinks(True)
        self.details.setTextInteractionFlags(Qt.TextBrowserInteraction)
        layout.addWidget(self.details)
        layout.addStretch(1)

    def _filter(self):
        query = self.search.text().casefold().strip().split()
        previous = self.selected()
        self.listing.blockSignals(True)
        self.listing.clear()
        geometry, by_id, error = self.catalogs[self.catalog_key]
        usgs = self.catalog_key in USGS_LAYERS
        for basin in geometry.basins:
            if not self._in_visible_catalog(basin):
                continue
            target = " ".join(str(value) for value in (
                basin.title, basin.object_id, basin.attributes.get("BASINS_AND_PLAYS_REGION"),
                basin.attributes.get("PROVINCE_NAME"), basin.attributes.get("SUB_REGIME"),
                basin.attributes.get("PROVCODE"),
            )).casefold()
            if any(word not in target for word in query):
                continue
            item = QListWidgetItem(basin.title, self.listing)
            item.setData(Qt.UserRole, basin.object_id)
            code = (basin.attributes.get("PROVCODE") if usgs and self.catalog_key != UNIT_LAYER
                    else basin.object_id)
            item.setToolTip(f"{basin.title} · {code}")
            if basin is previous:
                self.listing.setCurrentItem(item)
        self.listing.blockSignals(False)
        self.status.setToolTip(error)
        if error:
            downloader = {"cgg": "fetch_cgg_basins.py",
                          WORLD_LAYER: "fetch_usgs_world_provinces.py",
                          UNIT_LAYER: "fetch_usgs_west_siberia.py"}.get(self.catalog_key, "fetch_usgs_assessments.py")
            self.status.setText(f"Источник недоступен. Запустите tools/{downloader}.")
        elif self.catalog_key == WORLD_LAYER:
            known = sum(self._has_discovery(basin) for basin in geometry.basins)
            self.status.setText(f"Найдено {self.listing.count()} · {known} с открытиями · {len(by_id)} в реестре")
        else:
            credit = "USGS" if usgs else "© CGG GeoVerse"
            self.status.setText(f"{self.listing.count()} из {len(by_id)} объектов · {credit}")
        self._selection_changed()

    @staticmethod
    def _has_discovery(basin):
        return basin.attributes.get("ASSESSSTATUS") == USGS_LAYERS[WORLD_LAYER][1]

    def _in_visible_catalog(self, basin):
        return self.catalog_key != WORLD_LAYER or not self.known_only.isChecked() or self._has_discovery(basin)

    def selected(self):
        item = self.listing.currentItem()
        return self.catalogs[self.catalog_key][1].get(item.data(Qt.UserRole)) if item else None

    def _selection_changed(self, *_items):
        basin = self.selected()
        self.focus.setEnabled(basin is not None)
        self.unit_assessment_button.setVisible(bool(basin and self.catalog_key == UNIT_LAYER))
        self.publications_button.setVisible(
            bool(basin and self.catalog_key in USGS_LAYERS and self._references(basin)))
        if not basin:
            self.passport.clear()
        elif self.catalog_key in USGS_LAYERS:
            self.passport.setText(self._usgs_passport(basin))
        else:
            attrs = basin.attributes
            rows = [
                ("Регион", attrs.get("BASINS_AND_PLAYS_REGION")),
                ("Провинция", attrs.get("PROVINCE_NAME")),
                ("Тектоника", attrs.get("SUB_REGIME")),
                ("Среда", attrs.get("LOCATION")),
                ("Мощность осадков", f'{attrs["MAX_FILL_KM"]:g} км' if attrs.get("MAX_FILL_KM") else None),
                ("Площадь WGS84", f"{basin.area:,.0f} км²".replace(",", " ")),
                ("Изученность", attrs.get("EXP_STATUS")),
                ("Нефтегазовая система", attrs.get("PET_SYS_STATUS")),
            ]
            metadata = "<br>".join(f"{title} · {escape(str(value or 'нет данных'))}" for title, value in rows)
            self.passport.setText(f'<b>{escape(basin.title)}</b><br>{metadata}<br>'
                                  f'<a href="{CATALOG_URL}">{CATALOG_CREDIT}</a> · {basin.object_id}')
        self._refresh()

    def _references(self, basin):
        return (self.publications or {}).get(basin.attributes.get("PROVCODE"), ())

    def _usgs_passport(self, basin):
        if self.catalog_key == WORLD_LAYER:
            attrs = basin.attributes
            rank = attrs["OFR97_RANK"]
            evidence = []
            if rank is not None:
                evidence.append(f'<a href="{WORLD_DISCOVERY_URL}">Известные объёмы · USGS OFR 97-463</a> · место {rank}')
            elif attrs["WPA2000_DISCOVERY"]:
                evidence.append("Известные объёмы указаны в World Petroleum Assessment 2000")
            if attrs.get("GOGET_COUNT"):
                evidence.append(f'Объектов с добычей в контуре · {attrs["GOGET_COUNT"]} '
                                f'· данные по {attrs["GOGET_LAST_YEAR"]} г.<br>'
                                f'<a href="{GOGET_URL}">Global Energy Monitor</a> · '
                                f'<a href="{GOGET_LICENSE}">CC BY 4.0</a>')
            summary = "<br>".join(evidence) if evidence else "В использованных источниках сведений об открытиях нет"
            return (f"<b>{escape(basin.title)}</b><br>Код USGS · {basin.object_id}<br>{summary}"
                    f'<br><a href="{WORLD_RELEASE_URL}">Границы и атрибуты · USGS</a>')
        if self.catalog_key == UNIT_LAYER:
            attrs = basin.attributes
            area = f"{attrs['AreaAssessmentUnitSqKm']:,}".replace(",", " ")
            return (f"<b>{escape(basin.title)}</b><br>{escape(attrs['AUNAME'])}<br>"
                    f"Единица USGS · {basin.object_id}<br>"
                    f"Оценка {attrs['ASSESSYEAR']} года · {area} км² по форме USGS<br>"
                    f'<a href="{RELEASE_URL}">Релиз данных · USGS</a>')
        code = escape(str(basin.attributes["PROVCODE"]))
        marked = basin.attributes.get("ASSESSSTATUS") == USGS_LAYERS[self.catalog_key][1]
        status = "Тип оценки указан в USGS" if marked else "Тип оценки в записи не указан"
        references = self._references(basin)
        reference_note = (f"Публикаций в сервисе · {len(references)}" if not self.publication_error
                          else "Локальный индекс публикаций недоступен")
        return (f'<b>{escape(basin.title)}</b><br>Код USGS · {code}<br>{status}<br>{reference_note}'
                f'<br><a href="{USGS_PROGRAM_URL}">World Petroleum Assessment · USGS</a>')

    def _show_unit_assessment(self):
        basin = self.selected()
        if basin is not None and self.catalog_key == UNIT_LAYER:
            AssessmentUnitDialog(basin, self).exec()

    def _compare_units(self):
        if self.catalog_key != UNIT_LAYER:
            return
        units = self.catalogs[UNIT_LAYER][0].basins
        if not units:
            return
        selected = self.selected()
        dialog = AssessmentComparisonDialog(units, selected.object_id if selected else None, self)
        if dialog.exec() == QDialog.Accepted and self._select_object(dialog.selected_code):
            self._focus_basin()

    def _show_publications(self):
        basin = self.selected()
        if basin is None:
            return
        rows = []
        for item in self._references(basin):
            title = escape(item.title)
            if item.url:
                title = f'<a href="{escape(item.url, quote=True)}">{title}</a>'
            rows.append(f"<li>{item.year or 'Год не указан'} · {title}</li>")
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Публикации USGS · {basin.title}")
        dialog.resize(675, 440)
        layout = QVBoxLayout(dialog)
        index = QTextBrowser()
        index.setOpenExternalLinks(True)
        index.setHtml(f"<h3>{escape(basin.title)}</h3><ul>{''.join(rows)}</ul>")
        layout.addWidget(index)
        close = QPushButton("Закрыть")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def _change_layer(self):
        key = self.layer.currentData()
        usgs = key in USGS_LAYERS
        catalog_key = key if usgs else "cgg"
        if usgs:
            self._load_usgs(key)
        catalog_changed = catalog_key != self.catalog_key
        if catalog_changed:
            self.listing.blockSignals(True)
            self.listing.clear()
            self.listing.blockSignals(False)
            self.catalog_key = catalog_key
            self.hit_regions = []
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            title, search, focus = "Мировой каталог", "Бассейн, регион, тектонический тип", "Показать бассейн"
            if key == UNIT_LAYER:
                title, search, focus = "Западная Сибирь · USGS", "Единица оценки или код", "Показать единицу оценки"
            elif key == WORLD_LAYER:
                title, search, focus = "Нефтегазоносные провинции", "Провинция или код USGS", "Показать провинцию"
            elif usgs:
                title, search, focus = "Провинции USGS", "Провинция или код USGS", "Показать провинцию"
            self.caption.setText(title)
            self.search.setPlaceholderText(search)
            self.focus.setText(focus)
            self.paleo.setHidden(usgs)
            self.show_cgg.setVisible(usgs)
            self.known_only.setVisible(key == WORLD_LAYER)
            self.compare_units_button.setVisible(key == UNIT_LAYER and bool(self.catalogs[key][1]))
            self._filter()
        if key == "basins" or usgs:
            self.study_visible = False
        if key == "prospect" or usgs:
            self.window.set_age(0)
        if key == UNIT_LAYER and catalog_changed:
            self._camera_to((73.5, 64.0), 2.4)
        self._refresh()

    def _change_epoch(self):
        age = self.epoch.currentData()
        if age is not None:
            self.window.set_age(age)
        if self.layer.currentData() == "prospect" and self.window.age != 0:
            self.layer.setCurrentIndex(0)

    def _camera_to(self, coordinates, zoom):
        globe = self.window.globe
        globe.camera_lon, globe.camera_lat = self.window.model.point(*coordinates, round(self.window.age))
        globe.zoom = zoom
        self.window._zoom_changed()
        globe.update()

    def _focus_basin(self):
        basin = self.selected()
        if basin:
            if self.window.age:
                if self.catalog_key in USGS_LAYERS:
                    self.window.set_age(0)
                else:
                    self.paleo.setChecked(True)
            self._camera_to(basin.center, 2.0)

    def _restore_assessments(self):
        if not self.assessment_path.is_file():
            return
        try:
            # Keep source records even if the live CGG catalog has changed.
            self.assessments = load_assessments(self.assessment_path)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
            self.assessment_error = str(error)

    def _update_assessment_controls(self):
        total = len(self.assessments)
        linked = len(self.assessments.keys() & self.by_id.keys())
        self.export_assessments_button.setVisible(bool(total))
        self.assessment_status.setVisible(bool(total or self.assessment_error))
        self.assessment_status.setToolTip(self.assessment_error)
        if self.assessment_error:
            self.assessment_status.setText("Сохранённый набор оценок не удалось прочитать.")
        elif linked < total:
            self.assessment_status.setText(f"Привязано к CGG · {linked} из {total}. "
                                           "Остальные записи доступны в сохранённой копии.")
        else:
            self.assessment_status.setText(f"Сохранено оценок бассейнов · {total}")

    def _import_assessments(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Оценки бассейнов", "", "JSON (*.json)")
        if not filename:
            return
        try:
            assessments = load_assessments(Path(filename))
            save_assessments(self.assessment_path, assessments)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
            self.window.show_error(str(error))
            return
        self.assessments = assessments
        self.assessment_error = ""
        self._update_assessment_controls()
        if self.layer.currentData() not in CALCULATION_LAYERS:
            self.layer.setCurrentIndex(self.layer.findData("prospect"))
        self._refresh()

    def _export_assessments(self):
        filename, _ = QFileDialog.getSaveFileName(self, "Сохранить оценки бассейнов", "оценки-бассейнов.json",
                                                  "JSON (*.json)")
        if not filename:
            return
        path = Path(filename)
        if not path.suffix:
            path = path.with_suffix(".json")
        layer = self.layer.currentData()
        try:
            save_assessments(path, self.assessments, layer=layer if layer in CALCULATION_LAYERS else None,
                             age=self.window.age, basin_ids=self.by_id)
        except (OSError, ValueError) as error:
            self.window.show_error(str(error))

    def _open_study(self):
        self.study_visible = True
        if self.layer.currentData() == "basins" or self.catalog_key in USGS_LAYERS:
            self.layer.setCurrentIndex(self.layer.findData("oil"))
        if self.window.age > 220 or self.window.age == 0 and self.layer.currentData() != "prospect":
            self.window.set_age(99)
        self._camera_to(self.study.location, ROUTE_ZOOM if self.layer.currentData() in ("primary", "secondary") else 3.5)
        self._refresh()

    def _change_demo(self, enabled):
        if enabled and not self.study_visible:
            self._open_study()
        else:
            self._refresh()

    def _show_events(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Чкаловское · события нефтегазовой системы")
        dialog.resize(620, 460)
        layout = QVBoxLayout(dialog)
        timeline = QTextBrowser()
        rows = "".join(
            f'<tr><td width="103"><a href="age:{event["age"]}">{show_age(event["age"])} млн лет</a></td>'
            f'<td>{escape(event["text"])}</td></tr>' for event in self.study.events
        )
        rock_rows = "".join(
            f"<tr><td>{escape(rock['name'])}</td><td>{rock['toc_max_pct']:g}</td>"
            f"<td>{rock['hi_mg_hc_per_g_toc']:g}</td>"
            f"<td>{escape(rock['kerogen'])}</td>"
            f"<td>{show_age(rock['entry_ma'])}</td></tr>"
            for rock in self.study.source_rocks
        )
        rock_table = (
            '<h3>Материнские свиты в опубликованной модели</h3>'
            '<table cellspacing="8"><tr><th>Свита</th><th>TOC до, %</th>'
            '<th>HI, мг УВ/г TOC</th><th>Кероген</th><th>Вход в нефтяное окно, млн лет</th></tr>'
            f'{rock_rows}</table>' if rock_rows else ''
        )
        timeline.setHtml(f'<h3>{escape(self.study.name)}</h3>'
                         f'<table cellspacing="10">{rows}</table>{rock_table}<p>'
                         f'<a href="{self.study.source}">Kosmacheva и Fedorovich, 2021 · модель и рис. 8</a></p>')
        timeline.setOpenLinks(False)

        def activate(link):
            if link.scheme() == "age":
                self.study_visible = True
                self.layer.setCurrentIndex(self.layer.findData("oil"))
                self.window.set_age(float(link.path()))
                self._camera_to(self.study.location, 3.5)
                dialog.accept()
            else:
                QDesktopServices.openUrl(link)

        timeline.anchorClicked.connect(activate)
        layout.addWidget(timeline)
        close = QPushButton("Закрыть")
        close.clicked.connect(dialog.reject)
        layout.addWidget(close)
        dialog.exec()

    def age_changed(self):
        age = self.window.age
        displayed = round(age, 1)
        if self._displayed_age != displayed:
            self._displayed_age = displayed
            self.epoch.setCurrentIndex(max(0, self.epoch.findData(age)))
            self._refresh(redraw=False)

    @staticmethod
    def _score_legend():
        bands = ' · '.join(f'{swatch(color)} {bounds}' for color, bounds in
                           zip(SCORE_COLORS, ('0–34', '35–69', '70–100')))
        return f'{bands} · {swatch(NO_DATA)} нет данных'

    def _refresh(self, *_args, redraw=True):
        if not hasattr(self.window, "globe"):
            return
        key = self.layer.currentData()
        age = self.window.age
        if key in USGS_LAYERS:
            if age == 0:
                if key == UNIT_LAYER:
                    text = f"{swatch(USGS_MARKED)} Оценочные единицы USGS · оценка 2020 года"
                elif key == WORLD_LAYER:
                    text = (f"{swatch(USGS_MARKED)} Открытия USGS или добыча по GOGET"
                            f'<br><a href="{WORLD_DISCOVERY_URL}">Таблица открытых объёмов · USGS</a>'
                            f'<br><a href="{GOGET_URL}">Global Energy Monitor</a> · '
                            f'<a href="{GOGET_LICENSE}">CC BY 4.0</a>')
                    if not self.known_only.isChecked():
                        text += f"<br>{swatch(NO_DATA)} В источниках нет сведений об открытиях"
                else:
                    text = (f"{swatch(USGS_MARKED)} Тип оценки указан в USGS<br>"
                            f"{swatch(NO_DATA)} Тип в записи не указан")
                if self.show_cgg.isChecked():
                    text += f"<br>{swatch(CGG_COMPARISON)} Границы осадочных бассейнов CGG"
            else:
                text = "Границы USGS показаны на современной карте (0 млн лет)."
            self.show_cgg.setEnabled(age == 0 and bool(self.by_id))
        elif key == "basins":
            if age == 0:
                text = "Цвет контура по тектонической группе<br>" + " · ".join(
                    f"{swatch(color)} {name}" for name, color in GROUPS.values())
            elif self.paleo.isChecked() and self.selected():
                text = f"{swatch(EMPHASIS)} Перенос современного контура · опорная плита"
            else:
                text = "Современный каталог доступен на срезе 0 млн лет."
        else:
            result = self.study.scenario.evaluate(key, age)
            observation = escape(self.study.observations[key])
            reference = (f'<b>{escape(self.study.name)}</b><br>{observation}<br>'
                         f'<a href="{self.study.source}">Публикация · события и методика</a>')
            if key == "prospect" and age != 0:
                text = "Современная перспективность доступна на срезе 0 млн лет."
            elif self.study_visible and self.demo.isChecked():
                score = (f"{result.value:.0f}/100" if result.value is not None else "нет данных")
                text = (f"<b>Учебный индекс · {show_age(age)} млн лет</b><br>"
                        f"{swatch(score_color(result.value))} {score} · входы {result.known}/{result.total}<br>"
                        f"{self._score_legend()}")
                if key in ("primary", "secondary"):
                    text += "<br>Стрелки показывают условный маршрут."
                text += "<br><br>" + reference
            else:
                text = reference if self.study_visible else "Для слоя нужны оценки бассейнов или Чкаловский пример."
            basin = self.selected()
            if self.assessments and (key != "prospect" or age == 0):
                text += f"<br><br>{self._score_legend()}"
                if basin and basin.object_id in self.assessments:
                    source, model = self.assessments[basin.object_id]
                    item = model.evaluate(key, age)
                    score = f"{item.value:.0f}/100" if item.value is not None else "нет данных"
                    text += (f'<br>{swatch(score_color(item.value))} {score} · входы {item.known}/{item.total}'
                             f'<br>Источник · {escape(source)}')
                elif basin:
                    text += "<br>Выбранный бассейн · нет данных"
        self.details.setText(text)
        if redraw:
            self.window.globe.overlay_widget.update()

    @staticmethod
    def _ring_path(vertices):
        path = QPainterPath()
        if (vertices[:, 2] >= 0).all():
            path.addPolygon(QPolygonF([QPointF(x, y) for x, y, _ in vertices]))
            path.closeSubpath()
            return path, True
        for i, (x, y, z) in enumerate(vertices):
            if z >= 0:
                if i and vertices[i-1, 2] >= 0:
                    path.lineTo(x, y)
                else:
                    path.moveTo(x, y)
        if vertices[0, 2] >= 0 and vertices[-1, 2] >= 0:
            path.moveTo(*vertices[-1, :2])
            path.lineTo(*vertices[0, :2])
        return path, False

    def paint_overlay(self, painter, cx, cy, radius):
        self.hit_regions = []
        key = self.layer.currentData()
        globe = self.window.globe
        age = round(self.window.age)
        selected = self.selected()
        modern = self.window.age == 0
        frame = globe.displayed_frame
        if frame is None or globe.target is None:
            return
        mode, youngest, _, _ = globe.target
        target_age = self.window.age if mode == "dem" else youngest
        if frame[0] != mode or abs(frame[1] - target_age) > .001:
            return
        usgs = key in USGS_LAYERS
        if usgs and not modern:
            return
        geometry, by_id, _ = self.catalogs[self.catalog_key]
        shown = selected if modern or self.paleo.isChecked() else None
        if usgs and self.show_cgg.isChecked():
            painter.setPen(QPen(QColor(CGG_COMPARISON), .7, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            for _, vertices in self.geometry.projected(self.window, 0, None, cx, cy, radius, draw_all=True):
                painter.drawPath(self._ring_path(vertices)[0])
        composite = {}
        if modern or shown:
            colors = {oid: score_color(model.evaluate(key, self.window.age).value)
                      for oid, (_, model) in self.assessments.items()
                      if oid in self.by_id} if key in CALCULATION_LAYERS else {}
            for basin, vertices in geometry.projected(
                    self.window, age, shown, cx, cy, radius, draw_all=modern):
                if not self._in_visible_catalog(basin):
                    continue
                active = basin is selected
                if usgs:
                    marked = basin.attributes.get("ASSESSSTATUS") == USGS_LAYERS[key][1]
                    color = USGS_MARKED if marked else NO_DATA
                elif key == "basins":
                    group = basin.attributes.get("SUB_REGIME_GROUP")
                    color = GROUPS.get(group, ("", NO_DATA))[1]
                else:
                    color = colors.get(basin.object_id, NO_DATA)
                if active and basin.object_id not in colors:
                    color = EMPHASIS
                path, closed = self._ring_path(vertices)
                painter.setPen(QPen(QColor(color), 2.2 if active else 1.05,
                                    Qt.SolidLine if modern else Qt.DashLine))
                painter.setBrush(Qt.NoBrush)
                painter.drawPath(path)
                if closed:
                    composite.setdefault(basin.object_id, QPainterPath()).addPath(path)
        self.hit_regions = [(by_id[oid].area, oid, path) for oid, path in composite.items()]
        if usgs or key == "basins" or key == "prospect" and not modern:
            return
        if selected and selected.object_id in self.assessments and key in ("primary", "secondary"):
            _, model = self.assessments[selected.object_id]
            result = model.evaluate(key, self.window.age).value
            if result is not None and result > 0:
                plate = self.window.model.plate_id(*selected.center)
                points = [self.window.project(*self.window.model.point(lon, lat, age, plate), cx, cy, radius)
                          for lon, lat in model.paths.get(key, ())]
                self._draw_route(painter, points, score_color(result))
        if not self.study_visible:
            return

        plate = self.window.model.plate_id(*self.study.location)
        project = lambda lon, lat: self.window.project(
            *self.window.model.point(lon, lat, age, plate), cx, cy, radius)
        x, y, z = project(*self.study.location)
        if z < 0 or not (0 <= x <= globe.width() and 0 <= y <= globe.height()):
            return
        demo = self.demo.isChecked()
        result = self.study.scenario.evaluate(key, self.window.age).value if demo else None
        color = score_color(result) if demo else ACCENT
        if demo and result is not None and result > 0:
            coordinates = self.study.scenario.paths.get(key, ())
            self._draw_route(painter, [project(*point) for point in coordinates], color)
        self.window._marker(painter, x, y, color, "Чкаловское (ориентир)", True)
        if demo:
            painter.setFont(QFont("Segoe UI", 9))
            painter.drawText(QPointF(x+17, y+9), "учебный расчёт")

    @staticmethod
    def _draw_route(painter, points, color):
        if len(points) < 2 or any(z < 0 for _, _, z in points):
            return
        end, start = points[-1], points[-2]
        dx, dy = end[0]-start[0], end[1]-start[1]
        length = math.hypot(dx, dy)
        if length < 2:
            return
        painter.setPen(QPen(QColor(color), 2.7, Qt.DashLine))
        painter.setBrush(Qt.NoBrush)
        painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y, _ in points]))
        dx, dy = dx/length*9, dy/length*9
        x, y, _ = end
        painter.setPen(QPen(QColor(color), 1))
        painter.setBrush(QColor(color))
        painter.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x-dx+dy/2, y-dy-dx/2),
                                       QPointF(x-dx-dy/2, y-dy+dx/2)]))

    def pick(self, point):
        hits = [(area, oid) for area, oid, region in self.hit_regions if region.contains(point)]
        if hits:
            self._select_object(min(hits)[1])

    def _select_object(self, oid):
        if oid not in self.catalogs[self.catalog_key][1]:
            return False
        for index in range(self.listing.count()):
            item = self.listing.item(index)
            if item.data(Qt.UserRole) == oid:
                self.listing.setCurrentItem(item)
                self.listing.scrollToItem(item)
                return True
        if self.search.text():
            self.search.clear()
            return self._select_object(oid)
        return False
