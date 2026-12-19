"""Timeline browser for published petroleum-system records."""
from html import escape
from math import cos, radians

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from petroleum_history import CATEGORIES, HISTORY_FILE, ICS_URL, STOPS, load_history
from petroleum_panel import ACCENT, PetroleumPanel, show_age, swatch
from paleo_globe import MAX_ZOOM


GAS_DENSITY_COLORS = {
    100: "#77dff8", 150: "#64e9e8", 200: "#76edd1", 300: "#8fecb6",
    450: "#a5eea4", 900: "#ffd779", 1500: "#ffa272", 2400: "#ff847b",
}


class PetroleumHistoryPanel(QScrollArea):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.hits = []
        self.area_hits = []
        failure = ""
        try:
            self.observations = load_history(window.directory / "petroleum_data" / HISTORY_FILE)
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.observations = ()
            failure = str(error)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget(objectName="petroleumPanel")
        self.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(7)

        title = QLabel("НГМП и очаги генерации")
        title.setStyleSheet(f"color:{ACCENT}; font-size:13pt; font-weight:600;")
        layout.addWidget(title)
        self.epoch = QComboBox()
        self.epoch.setAccessibleName("Перейти к геологическому срезу")
        self.epoch.setMaxVisibleItems(14)
        self.epoch.activated.connect(self._jump_epoch)
        layout.addWidget(self.epoch)
        self.kinds = QComboBox()
        self.kinds.setAccessibleName("Временные слои")
        self.kinds.addItem("Все временные слои", None)
        for kind, (name, _) in CATEGORIES.items():
            self.kinds.addItem(name, kind)
        self.kinds.currentIndexChanged.connect(self._refresh_list)
        layout.addWidget(self.kinds)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Бассейн, свита или месторождение")
        self.search.setAccessibleName("Поиск материнских пород и генерации")
        self.search.textChanged.connect(self._refresh_list)
        layout.addWidget(self.search)
        self.horizons = QComboBox()
        self.horizons.setAccessibleName("Материнский горизонт или комплекс")
        self.horizons.currentIndexChanged.connect(self._refresh_list)
        layout.addWidget(self.horizons)
        self.current_slice = QCheckBox("В списке только текущий срез")
        self.current_slice.toggled.connect(self._refresh_list)
        layout.addWidget(self.current_slice)
        self.areas_only = QCheckBox("Только записи с контурами")
        self.areas_only.toggled.connect(self._refresh_list)
        layout.addWidget(self.areas_only)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setToolTip(failure)
        self.failure = bool(failure)
        layout.addWidget(self.status)
        self.records = QListWidget()
        self.records.setAccessibleName("Опубликованные записи нефтегазовых систем")
        self.records.setMinimumHeight(105)
        self.records.setMaximumHeight(164)
        self.records.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.records.currentItemChanged.connect(self._select)
        self.records.itemActivated.connect(self._show_on_map)
        layout.addWidget(self.records)
        self.jump = QPushButton("Перейти к возрасту и месту")
        self.jump.clicked.connect(self._show_on_map)
        layout.addWidget(self.jump)

        self.passport = QLabel()
        self.passport.setWordWrap(True)
        self.passport.setTextFormat(Qt.RichText)
        self.passport.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.passport.setOpenExternalLinks(True)
        layout.addWidget(self.passport)
        legend = QLabel("<br>".join(f"{swatch(color)} {name}" for name, color in CATEGORIES.values()))
        layout.addWidget(legend)
        notes = QLabel(
            'Метки показывают район или точку модели. В прошлом координаты перенесены по опорной плите.'
            f'<br><a style="color:{ACCENT}" href="{ICS_URL}">Границы интервалов · ICS</a>'
            f'<br><a style="color:{ACCENT}" href="https://doi.org/10.3133/b1931">Мировые карты НГМП · USGS</a>'
        )
        notes.setOpenExternalLinks(True)
        notes.setTextFormat(Qt.RichText)
        notes.setWordWrap(True)
        layout.addWidget(notes)
        layout.addStretch()
        self._matches = ()
        self._active = ()
        self._outline_ages = None
        self._refresh_list()

    def _jump_epoch(self, index):
        age = self.epoch.itemData(index)
        if age is None:
            return
        selected = self._selected()
        self.window.set_age(age)
        self.epoch.setCurrentIndex(0)
        candidates = [(i, self.observations[i]) for i in self._active
                      if self.observations[i].contour_age == age]
        if selected is not None:
            same_model = [(i, row) for i, row in candidates
                          if (row.place, row.formation) == (selected.place, selected.formation)]
            if same_model:
                candidates = same_model
        if candidates and len({row.place for _, row in candidates}) == 1:
            item_index, row = candidates[0]
            self._select_index(item_index)
            self._focus_record(row)

    def _selected(self):
        current = self.records.currentItem()
        if current is not None:
            return self.observations[current.data(Qt.UserRole)]
        return None

    def _select(self, *_items):
        record = self._selected()
        self.jump.setEnabled(record is not None)
        if record is None:
            self.passport.clear()
        else:
            title, color = CATEGORIES[record.kind]
            density = ""
            if record.gas_density:
                levels = " &nbsp; ".join(
                    f"{swatch(GAS_DENSITY_COLORS.get(line.minimum, color))} ≥{line.minimum}"
                    for line in record.gas_density
                )
                density = f"<br>Пороги плотности · млн м³/км²<br>{levels}"
            self.passport.setText(
                f"<b>{escape(record.formation)}</b><br>{escape(record.place)}<br>"
                f"{swatch(color)} {title} · {record.age_text()}<br>"
                f"{escape(record.note)}{density}<br>{escape(record.precision)}<br>"
                f'<a style="color:{ACCENT}" href="{escape(record.source_url, quote=True)}">'
                f'{escape(record.source_title)}</a>'
            )
        self._redraw()

    def _refresh_list(self, *_args):
        kind = self.kinds.currentData()
        words = self.search.text().casefold().split()
        areas_only = self.areas_only.isChecked()
        matches = tuple(index for index, row in enumerate(self.observations)
                        if (kind is None or kind == row.kind) and
                        (not areas_only or row.outlines) and
                        all(word in f"{row.place} {row.formation}".casefold() for word in words))
        choices = sorted({self.observations[i].formation for i in matches if self.observations[i].outlines})
        show_horizons = kind in ("gas", "gas_window", "gas_window_active") and len(choices) > 1
        horizon = self.horizons.currentData() if show_horizons else None
        with QSignalBlocker(self.horizons):
            self.horizons.clear()
            self.horizons.addItem("Все материнские горизонты", None)
            if show_horizons:
                for name in choices:
                    self.horizons.addItem(name, name)
                self.horizons.setCurrentIndex(max(0, self.horizons.findData(horizon)))
            self.horizons.setVisible(show_horizons)
        self._matches = tuple(i for i in matches if self.horizons.currentData() in (None, self.observations[i].formation))
        self._refresh_epochs()
        self.age_changed(rebuild=True)

    def _refresh_epochs(self):
        ages = tuple(sorted({age for index in self._matches
                             if (age := self.observations[index].contour_age) is not None},
                            reverse=True))
        if ages == self._outline_ages:
            return
        self._outline_ages = ages
        self.epoch.clear()
        self.epoch.addItem("Перейти к геологическому срезу", None)
        for age in ages:
            self.epoch.addItem(f"{show_age(age)} млн лет · контур по источнику", age)
        if ages:
            self.epoch.insertSeparator(self.epoch.count())
        for age, name in STOPS:
            if age not in ages:
                self.epoch.addItem(f"{name} · {age} млн лет", age)

    def age_changed(self, rebuild=False):
        age = self.window.age
        active = tuple(i for i in self._matches if self.observations[i].at_age(age))
        if rebuild or (self.current_slice.isChecked() and active != self._active):
            previous = self._selected()
            self.records.blockSignals(True)
            self.records.clear()
            indexes = active if self.current_slice.isChecked() else self._matches
            for index in indexes:
                row = self.observations[index]
                label = f"{row.age_text()} · {row.formation}\n{row.place}"
                item = QListWidgetItem(label, self.records)
                item.setForeground(QColor(CATEGORIES[row.kind][1]))
                item.setData(Qt.UserRole, index)
                item.setToolTip(f"{label}\n{CATEGORIES[row.kind][0]}")
                if row is previous:
                    self.records.setCurrentItem(item)
            self.records.blockSignals(False)
            self._select()
        self._active = active
        mode, nearby_age, _, _ = self.window.data.frames(age)
        if self.failure:
            self.status.setText("Каталог временных наблюдений недоступен.")
        elif active and mode != "dem" and nearby_age != age:
            self.status.setText(f"{show_age(age)} млн лет · записей {len(active)}. "
                                f"Ближайшая подложка · {show_age(nearby_age)} млн лет.")
        elif active:
            self.status.setText(f"{show_age(age)} млн лет · на срезе {len(active)} · в выборке {len(self._matches)}")
        else:
            self.status.setText(f"{show_age(age)} млн лет · на срезе нет записей по выбранным фильтрам")
        self._redraw()

    def _redraw(self):
        if hasattr(self.window, "globe") and self.window.tabs.currentWidget() is self:
            self.window.globe.overlay_widget.update()

    def _show_on_map(self, *_args):
        record = self._selected()
        if record is None:
            return
        if record.older == record.younger or not record.at_age(self.window.age):
            self.window.set_age(record.jump_age)
        self._focus_record(record)

    def _focus_record(self, record):
        globe = self.window.globe
        globe.camera_lon, globe.camera_lat = self.window.model.point(
            *record.location, self.window.age,
        )
        zoom = 2.3
        if record.outlines:
            lon, lat = record.location
            span = max(max(abs((x-lon+180) % 360-180) * cos(radians(lat)), abs(y-lat))
                       for ring in record.outlines for x, y in ring)
            zoom = min(MAX_ZOOM, max(1.0, 36 / max(span, 1.0)))
        globe.zoom = zoom
        self.window._zoom_changed()
        globe.update()
        self._redraw()

    def paint_overlay(self, painter, cx, cy, radius):
        self.hits = []
        self.area_hits = []
        globe = self.window.globe
        if globe.displayed_frame is None or globe.target is None:
            return
        mode, younger, _, _ = globe.target
        age = self.window.age
        if globe.displayed_frame[0] != mode or abs(globe.displayed_frame[1] - (age if mode == "dem" else younger)) > .001:
            return
        if mode != "dem" and younger != age:
            return  # The older raster is an illustration at a different time.
        selected = self._selected()
        groups = {}
        for index in sorted(self._active, key=lambda i: self.observations[i] is selected):
            row = self.observations[index]
            bounds = self._paint_areas(painter, row, index, row is selected, age, cx, cy, radius)
            if max(bounds.width(), bounds.height()) < 13:
                groups.setdefault(row.location, []).append(index)
            elif row is selected:
                painter.setPen(QPen(QColor("#f8f9f4"), 1))
                painter.drawText(bounds.topLeft() + QPointF(0, -7), row.formation)
        for location, indexes in groups.items():
            x, y, z = self.window.project(*self.window.model.point(*location, age), cx, cy, radius)
            if z < 0 or not (0 <= x <= globe.width() and 0 <= y <= globe.height()):
                continue
            active = any(self.observations[index] is selected for index in indexes)
            colors = list(dict.fromkeys(CATEGORIES[self.observations[index].kind][1] for index in indexes))
            point = QPointF(x, y)
            size = 7 if active else 5
            bounds = QRectF(x-size, y-size, 2*size, 2*size)
            span = 5760 // len(colors)
            painter.setPen(Qt.NoPen)
            for index, color in enumerate(colors):
                painter.setBrush(QColor(color))
                painter.drawPie(bounds, index * span, span)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#f8f9f4" if active else "#102532"), 1.7))
            painter.drawEllipse(bounds)
            self.hits.append((point, indexes))
            if active:
                painter.drawText(point + QPointF(10, -8), selected.formation)

    def _paint_areas(self, painter, row, index, selected, age, cx, cy, radius):
        if not row.outlines:
            return QRectF()
        plate = self.window.model.plate_id(*row.location)
        color = CATEGORIES[row.kind][1]

        def paint(outlines, holes, color, weight, alpha):
            paths = []
            for outline in (*outlines, *holes):
                ring = self.window.model.ring(outline[:-1], age, plate)
                vertices = np.array([self.window.project(*point, cx, cy, radius) for point in ring])
                paths.append(PetroleumPanel._ring_path(vertices))
            if holes and all(closed for _, closed in paths):
                area = QPainterPath()
                area.setFillRule(Qt.OddEvenFill)
                for path, _ in paths:
                    area.addPath(path)
                paths = [(area, True)]
            elif holes:
                paths = [(path, False) for path, _ in paths]
            edge = QColor(color)
            fill = QColor(edge)
            fill.setAlpha(alpha)
            painter.setPen(QPen(edge, weight))
            for path, closed in paths:
                painter.setBrush(fill if closed else Qt.NoBrush)
                painter.drawPath(path)
            return paths

        base = paint(row.outlines, row.holes, color, 2.4 if selected else 1.6, 65)
        for line in row.gas_density:
            paint(line.outlines, line.holes, GAS_DENSITY_COLORS.get(line.minimum, color), 1.4, 34)
        bounds = QRectF()
        for path, closed in base:
            bounds = bounds.united(path.boundingRect())
            if closed:
                self.area_hits.append((path, index))
        return bounds

    def pick(self, point):
        closest = min(self.hits, key=lambda hit: (point - hit[0]).manhattanLength(), default=None)
        if closest is not None and (point - closest[0]).manhattanLength() <= 12:
            indexes = closest[1]
            current = self.records.currentItem()
            active = current.data(Qt.UserRole) if current is not None else None
            target = indexes[(indexes.index(active) + 1) % len(indexes)] if active in indexes else indexes[0]
        else:
            indexes = sorted({index for path, index in self.area_hits if path.contains(point)}, reverse=True)
            selected = self._selected()
            current = next((i for i in indexes if self.observations[i] is selected), None)
            target = indexes[(indexes.index(current) + 1) % len(indexes)] if current is not None else next(iter(indexes), None)
        if target is not None:
            self._select_index(target)

    def _select_index(self, target):
        for number in range(self.records.count()):
            item = self.records.item(number)
            if item.data(Qt.UserRole) == target:
                self.records.setCurrentItem(item)
                self.records.scrollToItem(item)
                break
