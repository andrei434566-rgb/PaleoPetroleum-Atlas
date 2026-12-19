"""Desktop presentation of USGS West Siberian assessment inputs and results."""
from __future__ import annotations

from math import ceil, floor, log10, prod

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel,
    QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

RELEASE_URL = "https://doi.org/10.5066/P9PGOVUB"
REPORT_URL = "https://doi.org/10.3133/fs20223047"
FRACTILES = ("F95", "F50", "F5", "MN")
RESOURCE_HEADERS = ("F95", "F50", "F5", "Среднее")
DIALOG_STYLE = """
    QDialog { background: #0c2130; color: #ecf6f6; }
    QLabel { color: #ecf6f6; }
    QTableWidget { background: #0c2637; alternate-background-color: #143247;
                   color: #ecf6f6; gridline-color: #315066; }
    QHeaderView::section { background: #164154; color: #ecf6f6; padding: 6px; border: 0; }
"""

RESOURCE_ROWS = (
    ("Нефть, млн барр.", "OIL", "MMB"),
    ("Попутный газ, млрд фут³", "AG", "BCF"),
    ("Непопутный газ, млрд фут³", "NAGAS", "BCF"),
    ("NGL из попутного газа, млн барр.", "AGL", "MMB"),
    ("NGL из непопутного газа, млн барр.", "NAGL", "MMB"),
)
INPUT_ROWS = (
    ("Нефтяные скопления, число", "NumberOilFlds"),
    ("Газовые скопления, число", "NumberGasFlds"),
    ("Размер нефтяного скопления, млн барр.", "SzOilFldsMMBO"),
    ("Размер газового скопления, млрд фут³", "SzGasFldsBCFG"),
)
RISK_ROWS = (
    ("Достаточная генерация и заряд", "ChargeProb"),
    ("Коллектор, ловушка и покрышка", "RocksProb"),
    ("Благоприятное соотношение времени", "TimingProb"),
)


def _number(value):
    if value is None:
        return "—"
    if isinstance(value, int) or float(value).is_integer():
        return f"{value:,.0f}".replace(",", "\u202f")
    return f"{value:,.2f}".rstrip("0").replace(",", "\u202f").replace(".", ",")


def _percent(value):
    return f"{_number(value * 100)} %" if value is not None else "—"


def _table(headers, rows):
    table = QTableWidget(len(rows), len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().hide()
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionMode(QAbstractItemView.ExtendedSelection)
    table.setAlternatingRowColors(True)
    table.setWordWrap(True)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeToContents)
    header.setSectionResizeMode(0, QHeaderView.Stretch)
    _fill_table(table, rows)
    return table


def _fill_table(table, rows):
    table.setRowCount(len(rows))
    for row, values in enumerate(rows):
        for col, value in enumerate(values):
            cell = QTableWidgetItem(value)
            if col:
                cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            table.setItem(row, col, cell)
    table.resizeRowsToContents()


def _tab(tabs, title, explanation, headers, rows):
    page = QWidget()
    layout = QVBoxLayout(page)
    note = QLabel(explanation)
    note.setWordWrap(True)
    layout.addWidget(note)
    layout.addWidget(_table(headers, rows), 1)
    tabs.addTab(page, title)


class AssessmentUnitDialog(QDialog):
    def __init__(self, basin, parent=None):
        super().__init__(parent)
        self.setObjectName("usgsUnitDialog")
        self.setWindowTitle(f"Оценка USGS · {basin.title}")
        self.resize(765, 500)
        self.setMinimumSize(680, 445)
        self.setStyleSheet(DIALOG_STYLE)

        attrs = basin.attributes
        layout = QVBoxLayout(self)
        heading = QLabel(f"Единица {basin.object_id} · оценка {attrs['ASSESSYEAR']} года")
        heading.setStyleSheet("font-size: 14pt; font-weight: 600;")
        layout.addWidget(heading)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)

        resources = [[title, *map(_number, _resource_values(attrs, key, unit))]
                     for title, key, unit in RESOURCE_ROWS]
        _tab(tabs, "Ресурсы", "Опубликованные оценки неоткрытых технически извлекаемых ресурсов. "
             "F95, F50 и F5 соответствуют вероятностям 95%, 50% и 5% достичь или превысить "
             "указанный объём. NGL — жидкие фракции природного газа.",
             ("Ресурс", *RESOURCE_HEADERS), resources)

        inputs = [[title, *(_number(attrs.get(key + suffix))
                            for suffix in ("Min", "Med", "Max", "Mean"))]
                  for title, key in INPUT_ROWS]
        oil_count = _number(attrs.get("NumDiscAccumsGTMinSizeOil"))
        gas_count = _number(attrs.get("NumDiscAccumsGTMinSizeGas"))
        _tab(tabs, "Входы USGS",
             "Распределения числа и размера ещё не открытых скоплений, заданные USGS. "
             f"В форме отдельно указаны открытые скопления выше порога размера · "
             f"нефтяные {oil_count}, газовые {gas_count}.",
             ("Параметр", "Мин.", "Медиана", "Макс.", "Среднее"), inputs)

        factors = [attrs.get(key) for _, key in RISK_ROWS]
        calculated = prod(factors) if all(value is not None for value in factors) else None
        risk = [[label, _percent(value)] for (label, _), value in zip(RISK_ROWS, factors)]
        risk.extend([["Произведение факторов", _percent(calculated)],
                     ["Опубликованное значение USGS", _percent(attrs.get("AssessmentUnitProb"))]])
        _tab(tabs, "Геологический риск",
             "По методике USGS для традиционных ресурсов вероятность относится к наличию хотя бы "
             "одного неоткрытого скопления установленного минимального размера во всей оценочной единице. "
             "Значения для отдельных ловушек требуют локальных данных.",
             ("Фактор", "Вероятность"), risk)

        layout.addWidget(_sources_label())
        layout.addWidget(_close_buttons(self))


def _resource_values(attributes, key, unit):
    return tuple(attributes.get(f"{key}_{fractile}_{unit}") for fractile in FRACTILES)


def _sources_label():
    source = QLabel(
        f'<a style="color:#83e1ed" href="{RELEASE_URL}">Исходные файлы USGS</a> · '
        f'<a style="color:#83e1ed" href="{REPORT_URL}">Отчёт USGS 2022</a>')
    source.setOpenExternalLinks(True)
    source.setTextInteractionFlags(Qt.TextBrowserInteraction)
    return source


def _close_buttons(dialog):
    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    buttons.button(QDialogButtonBox.Close).setText("Закрыть")
    buttons.rejected.connect(dialog.reject)
    return buttons


class AssessmentRangePlot(QWidget):
    """Plot separate USGS resource distributions on a shared scale."""

    def __init__(self):
        super().__init__()
        self.records = ()
        self.setMinimumHeight(160)
        self.setAccessibleName("Диапазоны оценок ресурсов. Точные значения приведены в таблице.")

    def set_records(self, records):
        self.records = records
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor("#0b2739"))
        if not self.records:
            return

        largest = max((value for _, values in self.records for value in values if value is not None), default=0)
        target_step = max(1, largest) / 4
        magnitude = 10 ** floor(log10(target_step))
        step = next(factor * magnitude for factor in (1, 2, 5, 10) if factor * magnitude >= target_step)
        intervals = max(1, ceil(largest / step))
        end = intervals * step
        left = min(181, self.width() * .32)
        span = self.width() - left - 36
        top, bottom = 12, self.height() - 31
        ink = QColor("#e3f2f4")
        muted = QColor("#acc5d0")
        accent = QColor("#75dfe9")
        average = QColor("#ffd789")

        def point(value, y):
            return QPointF(left + span * value / end, y)

        for tick in range(intervals + 1):
            value = tick * step
            p = point(value, bottom)
            painter.setPen(QPen(QColor("#325065"), 1))
            painter.drawLine(QPointF(p.x(), top), p)
            painter.setPen(muted)
            painter.drawText(QRectF(p.x() - 35, bottom + 4, 70, 23), Qt.AlignHCenter, _number(value))

        row_height = (bottom - top) / len(self.records)
        for index, (name, (low, middle, high, mean)) in enumerate(self.records):
            y = top + (index + .5) * row_height
            painter.setPen(ink)
            label = painter.fontMetrics().elidedText(name, Qt.ElideRight, int(left - 18))
            painter.drawText(QRectF(10, y - 13, left - 18, 26), Qt.AlignVCenter, label)
            if low is not None and high is not None:
                painter.setPen(QPen(accent, 2))
                painter.drawLine(point(low, y), point(high, y))
                for endpoint in (low, high):
                    painter.drawLine(point(endpoint, y - 5), point(endpoint, y + 5))
            if middle is not None:
                painter.setPen(Qt.NoPen)
                painter.setBrush(accent)
                painter.drawEllipse(point(middle, y), 4.0, 4.0)
            if mean is not None:
                x = point(mean, y).x()
                painter.setPen(QPen(average, 1.5))
                painter.setBrush(Qt.NoBrush)
                painter.drawPolygon(QPolygonF([QPointF(x, y - 6), QPointF(x + 6, y),
                                                QPointF(x, y + 6), QPointF(x - 6, y)]))
        painter.end()


class AssessmentComparisonDialog(QDialog):
    def __init__(self, basins, selected_code=None, parent=None):
        super().__init__(parent)
        self.basins = sorted(basins, key=lambda basin: basin.object_id)
        self.selected_code = None
        self.setWindowTitle("Западная Сибирь · сравнение оценочных единиц USGS")
        self.resize(825, 474)
        self.setMinimumSize(695, 440)
        self.setStyleSheet(DIALOG_STYLE)
        layout = QVBoxLayout(self)

        controls = QHBoxLayout()
        label = QLabel("Ресурс")
        self.resource = QComboBox()
        self.resource.setAccessibleName("Ресурс для сравнения")
        for title, _, _ in RESOURCE_ROWS:
            self.resource.addItem(title)
        label.setBuddy(self.resource)
        controls.addWidget(label)
        controls.addWidget(self.resource, 1)
        layout.addLayout(controls)

        self.plot = AssessmentRangePlot()
        layout.addWidget(self.plot, 1)
        legend = QLabel("Отрезок F95–F5 · точка F50 · ромб — среднее")
        layout.addWidget(legend)

        self.table = _table(("Оценочная единица", *RESOURCE_HEADERS), ())
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setMinimumHeight(108)
        layout.addWidget(self.table)

        footer = QHBoxLayout()
        footer.addWidget(_sources_label(), 1)
        buttons = _close_buttons(self)
        self.focus_button = buttons.addButton("Показать на карте", QDialogButtonBox.ActionRole)
        self.focus_button.setEnabled(False)
        self.focus_button.clicked.connect(self._choose_unit)
        footer.addWidget(buttons)
        layout.addLayout(footer)

        self.table.currentCellChanged.connect(
            lambda row, _col, _prev_row, _prev_col: self.focus_button.setEnabled(row >= 0))
        self.resource.currentIndexChanged.connect(self._update_resource)
        self._update_resource()
        for row, basin in enumerate(self.basins):
            if basin.object_id == selected_code:
                self.table.selectRow(row)
                break

    def _update_resource(self):
        _, key, unit = RESOURCE_ROWS[self.resource.currentIndex()]
        records = [(basin.title, _resource_values(basin.attributes, key, unit)) for basin in self.basins]
        self.plot.set_records([(name.replace(" Западно-Сибирского бассейна", " бассейна"), values)
                               for name, values in records])
        _fill_table(self.table, [(label, *map(_number, values)) for label, values in records])

    def _choose_unit(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.basins):
            self.selected_code = self.basins[row].object_id
            self.accept()
