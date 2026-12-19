from pathlib import Path
from copy import deepcopy
import multiprocessing as mp
import os
import queue
import shutil
import sys
import traceback

from PySide6.QtCore import Qt, QTimer, QUrl, QLockFile
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox,
    QLineEdit, QFileDialog, QMessageBox, QProgressBar, QFrame, QScrollArea,
    QFormLayout, QStackedWidget, QListWidget, QListWidgetItem, QSlider,
    QTabWidget, QDialog, QDialogButtonBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QInputDialog, QAbstractItemView, QSizePolicy,
)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput

from app_paths import is_portable, resolve_root
from version import APP_NAME, LICENSE_SPDX, LICENSE_TITLE, __version__ as APP_VERSION
from core import worker_entry, safe_name
from presets import DEFAULT, normalize, read_json, write_json, engine_manifest

ROOT = resolve_root()
DEFAULT_VOICES = [
    ('Дмитрий · русский · мужской', 'ru-RU-DmitryNeural'),
    ('Светлана · русский · женский', 'ru-RU-SvetlanaNeural'),
    ('Алекс · английский · мужской', 'en-US-GuyNeural'),
    ('Дженни · английский · женский', 'en-US-JennyNeural'),
]
LOCAL_MODEL_RELATIVE = 'models/ru_RU-ruslan-medium.onnx'
EXAMPLE = 'Привет! Это демонстрация Voice Studio.\n\nНапишите или вставьте свой текст, выберите голос и нажмите «Создать аудио».\n\nГотовую запись можно прослушать прямо в приложении.'


def human_size(size):
    value = float(size)
    for unit in ('Б', 'КБ', 'МБ', 'ГБ'):
        if value < 1024 or unit == 'ГБ':
            return f'{value:.0f} {unit}' if unit == 'Б' else f'{value:.1f} {unit}'
        value /= 1024
    return f'{value:.1f} ГБ'


def folder_size(path):
    total = 0
    try:
        for item in Path(path).rglob('*'):
            try:
                if item.is_file():
                    total += item.stat().st_size
            except OSError:
                pass
    except OSError:
        pass
    return total


def load_saved_voices():
    try:
        raw = read_json(ROOT / 'data/voices.json')
        if isinstance(raw, list):
            voices = [(str(pair[0]), str(pair[1])) for pair in raw
                      if isinstance(pair, (list, tuple)) and len(pair) == 2]
            if voices:
                return voices
    except Exception:
        pass
    return [*DEFAULT_VOICES]


def rotate_session_log():
    log_dir = ROOT / 'data/logs'
    path = log_dir / 'session.log'
    try:
        if path.is_file() and path.stat().st_size > 2 * 1024 * 1024:
            backup = log_dir / 'session.log.1'
            backup.unlink(missing_ok=True)
            path.replace(backup)
    except OSError:
        pass


def first_run_hint():
    model = ROOT / LOCAL_MODEL_RELATIVE
    installed = model.is_file() and Path(str(model) + '.json').is_file()
    return 'Для офлайн-озвучки скачайте модель «Руслан» в разделе «Движки и модели»' if not installed else ''

STYLE = '''
QWidget { font-family: "Segoe UI"; font-size: 10pt; color: #1b2940; }
QMainWindow, QDialog { background: #f3f5f9; }
QFrame#card { background: white; border: 1px solid #e1e6ef; border-radius: 14px; }
QLabel#title { font-size: 24pt; font-weight: 700; color: #14243b; }
QLabel#subtitle, QLabel#muted { color: #788397; }
QLabel#section { font-size: 12pt; font-weight: 600; }
QLabel#badge { color: #287b67; background: #e6f4ef; border-radius: 12px; padding: 7px 12px; }
QPushButton { background: #fff; border: 1px solid #dbe1eb; border-radius: 8px; padding: 8px 12px; }
QPushButton:hover { border-color: #879ebd; background: #f3f7fc; }
QPushButton:pressed { background: #e8eef8; }
QPushButton:disabled { color: #a5acb7; background: #f3f4f7; }
QPushButton#primary { background: #ec704f; color: white; border: 0; font-weight: 600; padding: 12px 20px; }
QPushButton#primary:hover { background: #dd6040; }
QPushButton#primary:disabled { background: #deb3a7; }
QPushButton#quiet { background: #eef3fa; border: 0; }
QPlainTextEdit, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
 background: white; border: 1px solid #dce3ee; border-radius: 7px; padding: 6px; selection-background-color: #dce9ff;
}
QPlainTextEdit:focus, QLineEdit:focus { border-color: #8aa9d4; }
QPlainTextEdit#editor { border: none; font-size: 12pt; padding: 10px; }
QComboBox { min-height: 22px; }
QComboBox::drop-down { border: 0; width: 24px; }
QCheckBox { spacing: 7px; }
QCheckBox::indicator { width: 15px; height: 15px; }
QProgressBar { border: 0; background: #e5eaf3; border-radius: 4px; height: 7px; text-align: center; }
QProgressBar::chunk { background: #ec704f; border-radius: 4px; }
QTabWidget::pane { border: 0; background: white; }
QTabBar::tab { padding: 8px 14px; color: #788397; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #243c5b; border-bottom: 2px solid #ec704f; }
QListWidget, QTableWidget { background: white; border: 1px solid #e3e8f0; border-radius: 7px; }
QListWidget::item { padding: 9px; border-bottom: 1px solid #f0f3f8; }
QListWidget::item:selected { background: #eaf1fb; color: #18385d; }
QHeaderView::section { background: #eef2f8; border: 0; padding: 8px; font-weight: 600; }
QScrollArea { border: 0; background: transparent; }
QWidget#controlScrollContent { background: transparent; }
QScrollBar:vertical { width: 9px; background: #f2f4f8; }
QScrollBar::handle:vertical { background: #ccd5e2; border-radius: 4px; min-height: 25px; }
QSlider::groove:horizontal { height: 5px; background: #e0e6ef; border-radius: 2px; }
QSlider::handle:horizontal { background: #ec704f; width: 13px; margin: -4px 0; border-radius: 6px; }
'''


def icon():
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor('#14243b'))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(0, 0, 64, 64, 15, 15)
    painter.setBrush(QColor('#ff906b'))
    for x, height in [(12, 16), (22, 30), (32, 42), (42, 26), (52, 12)]:
        painter.drawRoundedRect(x-3, (64-height)/2, 6, height, 3, 3)
    painter.end()
    return QIcon(pixmap)


def button(text, callback, name=None):
    value = QPushButton(text)
    if name:
        value.setObjectName(name)
    value.clicked.connect(callback)
    return value


def card():
    frame = QFrame()
    frame.setObjectName('card')
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(12)
    return frame, layout


def spin(low, high, value, suffix=''):
    widget = QSpinBox()
    widget.setRange(low, high)
    widget.setValue(value)
    widget.setSuffix(suffix)
    return widget


class VariantsDialog(QDialog):
    def __init__(self, parent, current, variants):
        super().__init__(parent)
        self.setWindowTitle('Варианты озвучки')
        self.resize(720, 440)
        self.current, self.variants, self.selected = current, deepcopy(variants), None
        layout = QVBoxLayout(self)
        info = QLabel('Сохраните текущие настройки как вариант. Варианты могут использовать разные движки.')
        info.setWordWrap(True)
        layout.addWidget(info)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(['Название', 'Движок', 'Голос / модель'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)
        actions = QHBoxLayout()
        actions.addWidget(button('Добавить текущие', self.add))
        actions.addWidget(button('Переименовать', self.rename))
        actions.addWidget(button('Удалить', self.remove))
        actions.addWidget(button('Загрузить настройки', self.load))
        layout.addLayout(actions)
        done = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        done.button(QDialogButtonBox.StandardButton.Save).setText('Применить')
        done.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
        done.accepted.connect(self.accept)
        done.rejected.connect(self.reject)
        layout.addWidget(done)
        self.refresh()

    def refresh(self):
        self.table.setRowCount(len(self.variants))
        for row, item in enumerate(self.variants):
            params = item['parameters']
            values = [item['name'], item['provider'], params.get('voice', Path(params.get('model_path', '')).name)]
            for col, value in enumerate(values):
                self.table.setItem(row, col, QTableWidgetItem(value))

    def add(self):
        name, ok = QInputDialog.getText(self, 'Добавить вариант', 'Название:', text=self.current['name'])
        if ok and name.strip():
            item = deepcopy(self.current)
            item.update(name=name.strip(), variants=[])
            self.variants.append(item)
            self.refresh()

    def rename(self):
        row = self.table.currentRow()
        if row < 0:
            return
        name, ok = QInputDialog.getText(self, 'Название варианта', 'Название:', text=self.variants[row]['name'])
        if ok and name.strip():
            self.variants[row]['name'] = name.strip()
            self.refresh()

    def remove(self):
        row = self.table.currentRow()
        if row >= 0:
            self.variants.pop(row)
            self.refresh()

    def load(self):
        row = self.table.currentRow()
        if row >= 0:
            self.selected = self.variants[row]
            self.accept()


class ScenesDialog(QDialog):
    def __init__(self, parent, text, profiles):
        super().__init__(parent)
        self.setWindowTitle('Запись из фрагментов')
        self.resize(900, 530)
        self.profiles, self.tasks = profiles, []
        layout = QVBoxLayout(self)
        label = QLabel('Каждый фрагмент озвучивается выбранным профилем. Итог объединяется в одну запись. Текст ячеек можно редактировать.')
        label.setWordWrap(True)
        layout.addWidget(label)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(['Текст фрагмента', 'Профиль голоса'])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 260)
        self.table.setWordWrap(True)
        layout.addWidget(self.table)
        for paragraph in [p.strip() for p in text.split('\n\n') if p.strip()]:
            self.add(paragraph)
        actions = QHBoxLayout()
        actions.addWidget(button('Добавить фрагмент', lambda: self.add('Новый фрагмент')))
        actions.addWidget(button('Убрать выбранный', self.remove))
        actions.addStretch()
        actions.addWidget(button('Собрать запись', self.submit, 'primary'))
        actions.addWidget(button('Отмена', self.reject))
        layout.addLayout(actions)

    def add(self, text):
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setRowHeight(row, 72)
        self.table.setItem(row, 0, QTableWidgetItem(text))
        combo = QComboBox()
        for profile in self.profiles:
            combo.addItem(profile['name'], profile)
        self.table.setCellWidget(row, 1, combo)

    def remove(self):
        if self.table.currentRow() >= 0:
            self.table.removeRow(self.table.currentRow())

    def submit(self):
        tasks = []
        for row in range(self.table.rowCount()):
            text = self.table.item(row, 0).text().strip()
            if text:
                tasks.append({'text': text, 'preset': self.table.cellWidget(row, 1).currentData(),
                              'name': f'Фрагмент {row+1:02d}'})
        if not tasks:
            QMessageBox.information(self, 'Нет фрагментов', 'Добавьте текст хотя бы в один фрагмент.')
            return
        self.tasks = tasks
        self.accept()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        for name in ('presets', 'engines', 'models', 'audio', 'data/cache', 'data/logs'):
            (ROOT/name).mkdir(parents=True, exist_ok=True)
        rotate_session_log()
        self.setWindowTitle(f'{APP_NAME} {APP_VERSION} — текст в аудио')
        self.setWindowIcon(icon())
        self.resize(1260, 900)
        self.setMinimumSize(1080, 740)
        self.current_template, self.variants = deepcopy(DEFAULT), []
        self.process, self.events, self.cancel_event = None, None, None
        self.finished_event, self.preview_job = False, False
        self._scanned_dir = None
        self.voices = load_saved_voices()
        self.make_ui()
        self.load_state()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(150)
        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.audio_output.setVolume(.7)
        self.player.setAudioOutput(self.audio_output)
        self.player.durationChanged.connect(self.duration_changed)
        self.player.positionChanged.connect(self.position_changed)
        self.player.errorOccurred.connect(lambda *_: self.status.setText('Плеер: ' + self.player.errorString()))
        self.scan_audio()
        hint = first_run_hint()
        if hint:
            self.status.setText('Готов к работе · ' + hint)

    def make_ui(self):
        center = QWidget()
        self.setCentralWidget(center)
        outer = QVBoxLayout(center)
        outer.setContentsMargins(26, 22, 26, 22)
        outer.setSpacing(18)
        header = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(icon().pixmap(48, 48))
        header.addWidget(logo)
        titles = QVBoxLayout()
        title = QLabel('Voice Studio')
        title.setObjectName('title')
        titles.addWidget(title)
        subtitle = QLabel('Ваш текст. Нужный голос. Готовая запись.')
        subtitle.setObjectName('subtitle')
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch()
        self.badge = QLabel('Edge TTS · интернет')
        self.badge.setObjectName('badge')
        header.addWidget(self.badge)
        header.addWidget(button('Движки и модели', self.manage_engines))
        header.addWidget(button('Настройки', self.open_settings))
        outer.addLayout(header)

        columns = QHBoxLayout()
        columns.setSpacing(18)
        left_widget = QWidget()
        left_widget.setObjectName('controlScrollContent')
        left = QVBoxLayout(left_widget)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(14)
        controls, form_layout = card()
        section = QLabel('Профиль голоса')
        section.setObjectName('section')
        form_layout.addWidget(section)
        self.profile_combo = QComboBox()
        self.profile_combo.setAccessibleName('Сохранённый пресет')
        self.profile_combo.activated.connect(self.choose_preset)
        form_layout.addWidget(self.profile_combo)
        profile_actions = QHBoxLayout()
        profile_actions.addWidget(button('Импорт JSON', self.import_preset))
        profile_actions.addWidget(button('Сохранить JSON', self.save_preset))
        form_layout.addLayout(profile_actions)
        self.preset_name = QLineEdit(DEFAULT['name'])
        self.preset_name.setPlaceholderText('Название пресета')
        self.preset_name.setAccessibleName('Название пресета')
        form_layout.addWidget(self.preset_name)
        self.engine_combo = QComboBox()
        self.engine_combo.setAccessibleName('Движок озвучки')
        self.reload_engines()
        self.engine_combo.currentIndexChanged.connect(self.engine_changed)
        form_layout.addWidget(self.engine_combo)

        self.engine_pages = QStackedWidget()
        edge_page = QWidget()
        edge_form = QFormLayout(edge_page)
        edge_form.setContentsMargins(0, 0, 0, 0)
        self.voice_combo = QComboBox()
        self.voice_combo.setEditable(True)
        self.voice_combo.setAccessibleName('Голос')
        self.fill_voices()
        edge_form.addRow('Голос', self.voice_combo)
        self.rate = spin(-80, 200, -23, ' %')
        self.rate.setAccessibleName('Скорость речи')
        self.pitch = spin(-100, 100, 0, ' Гц')
        self.pitch.setAccessibleName('Высота голоса')
        edge_form.addRow('Скорость', self.rate)
        edge_form.addRow('Высота', self.pitch)
        edge_form.addRow(button('Обновить список голосов', self.refresh_voices, 'quiet'))
        self.engine_pages.addWidget(edge_page)

        piper_page = QWidget()
        piper_form = QFormLayout(piper_page)
        piper_form.setContentsMargins(0, 0, 0, 0)
        self.model = QLineEdit('models/ru_RU-ruslan-medium.onnx')
        self.model.setAccessibleName('Модель Piper')
        piper_form.addRow('Модель', self.model)
        piper_form.addRow(button('Подключить модель .onnx', self.choose_model))
        self.length = QDoubleSpinBox()
        self.length.setRange(.25, 4)
        self.length.setSingleStep(.05)
        self.length.setValue(1.3)
        self.noise = QDoubleSpinBox()
        self.noise_w = QDoubleSpinBox()
        for value in (self.noise, self.noise_w):
            value.setRange(0, 2)
            value.setSingleStep(.05)
            value.setValue(.85)
        piper_form.addRow('Длительность ×', self.length)
        piper_form.addRow('Вариативность звука', self.noise)
        piper_form.addRow('Вариативность ритма', self.noise_w)
        self.engine_pages.addWidget(piper_page)

        custom_page = QWidget()
        custom_form = QFormLayout(custom_page)
        custom_form.setContentsMargins(0, 0, 0, 0)
        custom_hint = QLabel('Параметры передаются внешнему движку через подстановки {voice}, {rate}, {volume}, {pitch}.')
        custom_hint.setObjectName('muted')
        custom_hint.setWordWrap(True)
        custom_form.addRow(custom_hint)
        self.custom_voice = QLineEdit()
        self.custom_voice.setAccessibleName('Голос внешнего движка')
        self.custom_voice.setPlaceholderText('Имя голоса или путь к модели')
        self.custom_rate = QLineEdit('+0%')
        self.custom_rate.setAccessibleName('Скорость внешнего движка')
        self.custom_pitch = QLineEdit('+0Hz')
        self.custom_pitch.setAccessibleName('Высота внешнего движка')
        custom_form.addRow('Голос (voice)', self.custom_voice)
        custom_form.addRow('Скорость (rate)', self.custom_rate)
        custom_form.addRow('Высота (pitch)', self.custom_pitch)
        self.engine_pages.addWidget(custom_page)
        form_layout.addWidget(self.engine_pages)
        volume_form = QFormLayout()
        self.volume = spin(-90, 100, 0, ' %')
        self.volume.setAccessibleName('Громкость синтеза')
        volume_form.addRow('Громкость', self.volume)
        form_layout.addLayout(volume_form)
        left.addWidget(controls)

        processing, processing_layout = card()
        label = QLabel('Обработка и экспорт')
        label.setObjectName('section')
        processing_layout.addWidget(label)
        self.normalize_audio = QCheckBox('Выровнять громкость')
        self.normalize_audio.setToolTip('Выравнивание может уменьшить эффект настройки громкости синтеза.')
        self.trim = QCheckBox('Сократить длинные паузы')
        self.trim.setChecked(True)
        processing_layout.addWidget(self.normalize_audio)
        processing_layout.addWidget(self.trim)
        export_row = QHBoxLayout()
        self.format = QComboBox()
        self.format.addItems(['MP3', 'WAV'])
        self.bitrate = QComboBox()
        self.bitrate.addItems(['64 кбит/с', '96 кбит/с', '128 кбит/с', '192 кбит/с'])
        self.bitrate.setCurrentIndex(1)
        self.format.currentTextChanged.connect(lambda text: self.bitrate.setEnabled(text == 'MP3'))
        export_row.addWidget(self.format)
        export_row.addWidget(self.bitrate)
        processing_layout.addLayout(export_row)
        self.batch = QCheckBox('Создать все варианты пресета')
        processing_layout.addWidget(self.batch)
        processing_layout.addWidget(button('Настроить варианты…', self.edit_variants))
        processing_layout.addWidget(button('Сбросить настройки', lambda: self.apply_preset(DEFAULT), 'quiet'))
        left.addWidget(processing)
        left.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(left_widget)
        scroll.setFixedWidth(360)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        columns.addWidget(scroll)

        right = QVBoxLayout()
        right.setSpacing(14)
        editor_card, editor_layout = card()
        editor_header = QHBoxLayout()
        label = QLabel('Текст для озвучки')
        label.setObjectName('section')
        editor_header.addWidget(label)
        editor_header.addStretch()
        editor_header.addWidget(button('Открыть TXT', self.open_text))
        editor_header.addWidget(button('Сохранить TXT', self.save_text))
        editor_layout.addLayout(editor_header)
        self.editor = QPlainTextEdit()
        self.editor.setObjectName('editor')
        self.editor.setAccessibleName('Текст для озвучки')
        self.editor.setPlaceholderText('Напишите текст или откройте TXT-файл…\n\nПустая строка разделяет абзацы. Для разных голосов используйте запись из фрагментов.')
        self.editor.setMinimumHeight(180)
        self.editor.textChanged.connect(self.update_count)
        editor_layout.addWidget(self.editor, 1)
        editor_footer = QHBoxLayout()
        self.count = QLabel('0 символов')
        self.count.setObjectName('muted')
        editor_footer.addWidget(self.count)
        editor_footer.addStretch()
        editor_footer.addWidget(button('Вставить пример', lambda: self.editor.setPlainText(EXAMPLE), 'quiet'))
        self.scenes_button = button('По фрагментам…', self.scenes)
        editor_footer.addWidget(self.scenes_button)
        editor_layout.addLayout(editor_footer)
        right.addWidget(editor_card, 1)

        output_card, output_layout = card()
        output_row = QHBoxLayout()
        self.filename = QLineEdit('Моя озвучка')
        self.filename.setAccessibleName('Название аудиофайла')
        self.filename.setPlaceholderText('Название записи')
        output_row.addWidget(self.filename, 1)
        self.preview_button = button('Прослушать пример', lambda: self.generate(True))
        self.generate_button = button('Создать аудио', self.generate, 'primary')
        self.cancel_button = button('Отмена', self.cancel)
        self.cancel_button.setEnabled(False)
        output_row.addWidget(self.preview_button)
        output_row.addWidget(self.generate_button)
        output_row.addWidget(self.cancel_button)
        output_layout.addLayout(output_row)
        folder_row = QHBoxLayout()
        self.output_dir = QLineEdit(str(ROOT/'audio'))
        self.output_dir.setAccessibleName('Папка сохранения аудио')
        self.output_dir.editingFinished.connect(self.output_dir_edited)
        folder_row.addWidget(QLabel('Папка'))
        folder_row.addWidget(self.output_dir, 1)
        folder_row.addWidget(button('Выбрать…', self.choose_output))
        output_layout.addLayout(folder_row)
        self.status = QLabel('Готов к работе · Дмитрий выбран по умолчанию')
        self.status.setObjectName('muted')
        self.status.setWordWrap(True)
        output_layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(7)
        output_layout.addWidget(self.progress)
        right.addWidget(output_card)

        results_card, results_layout = card()
        results_layout.setContentsMargins(12, 6, 12, 12)
        self.tabs = QTabWidget()
        self.results = QListWidget()
        self.results.setAccessibleName('Готовые аудиозаписи')
        self.results.itemDoubleClicked.connect(lambda _: self.play_selected())
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1500)
        self.tabs.addTab(self.results, 'Готовые записи')
        self.tabs.addTab(self.log, 'Журнал')
        self.tabs.setMaximumHeight(150)
        results_layout.addWidget(self.tabs)
        player_row = QHBoxLayout()
        player_row.addWidget(button('Пуск / пауза', self.toggle_play))
        self.seek = QSlider(Qt.Orientation.Horizontal)
        self.seek.sliderMoved.connect(lambda v: self.player.setPosition(v))
        player_row.addWidget(self.seek, 1)
        self.player_time = QLabel('00:00 / 00:00')
        player_row.addWidget(self.player_time)
        player_row.addWidget(button('Открыть папку', self.open_folder))
        results_layout.addLayout(player_row)
        right.addWidget(results_card)
        columns.addLayout(right, 1)
        outer.addLayout(columns, 1)
        for combo in (self.profile_combo, self.engine_combo, self.voice_combo):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(12)
            combo.setMinimumWidth(0)
            combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.reload_presets()

    def update_count(self):
        self.count.setText(f'{len(self.editor.toPlainText()):,} символов'.replace(',', ' '))

    def reload_engines(self):
        previous = self.engine_combo.currentData()
        self.engine_combo.blockSignals(True)
        self.engine_combo.clear()
        self.engine_combo.addItem('Microsoft Edge TTS · онлайн', 'edge_tts')
        self.engine_combo.addItem('Piper · на компьютере', 'piper')
        for path in sorted((ROOT/'engines').glob('*.json')):
            try:
                manifest = engine_manifest(read_json(path))
                self.engine_combo.addItem(manifest['name'], manifest['id'])
            except Exception:
                pass
        index = self.engine_combo.findData(previous)
        self.engine_combo.setCurrentIndex(max(0, index))
        self.engine_combo.blockSignals(False)

    def fill_voices(self):
        old = self.voice_combo.currentData() or self.voice_combo.currentText()
        self.voice_combo.clear()
        for name, identifier in self.voices:
            self.voice_combo.addItem(name, identifier)
        index = self.voice_combo.findData(old)
        self.voice_combo.setCurrentIndex(max(0, index))

    def engine_changed(self):
        provider = self.engine_combo.currentData()
        if provider == 'piper':
            page, badge = 1, 'Piper · без интернета'
        elif provider == 'edge_tts':
            page, badge = 0, 'Edge TTS · интернет'
        else:
            page, badge = 2, 'Внешний движок'
        self.engine_pages.setCurrentIndex(page)
        self.engine_pages.setFixedHeight(self.engine_pages.currentWidget().sizeHint().height())
        self.badge.setText(badge)

    def current_preset(self):
        provider = self.engine_combo.currentData()
        if provider == 'piper':
            params = {'model_path': self.model.text().strip(), 'length_scale': self.length.value(),
                      'noise_scale': self.noise.value(), 'noise_w_scale': self.noise_w.value(),
                      'volume': f'{self.volume.value():+d}%'}
        elif provider == 'edge_tts':
            voice = self.voice_combo.currentData() if self.voice_combo.currentText() == self.voice_combo.itemText(self.voice_combo.currentIndex()) else self.voice_combo.currentText()
            params = {'voice': voice or self.voice_combo.currentText(), 'rate': f'{self.rate.value():+d}%',
                      'volume': f'{self.volume.value():+d}%', 'pitch': f'{self.pitch.value():+d}Hz'}
        else:
            params = {'voice': self.custom_voice.text().strip(),
                      'rate': self.custom_rate.text().strip() or '+0%',
                      'volume': f'{self.volume.value():+d}%',
                      'pitch': self.custom_pitch.text().strip() or '+0Hz'}
        preset = deepcopy(self.current_template)
        preset.update(name=self.preset_name.text().strip() or 'Мой пресет', provider=provider, parameters=params,
            postprocess={'normalize_loudness': self.normalize_audio.isChecked(), 'shorten_long_pauses': self.trim.isChecked()},
            export={'format': self.format.currentText().lower(), 'bitrate_kbps': int(self.bitrate.currentText().split()[0])},
            variants=deepcopy(self.variants))
        return normalize(preset)

    def apply_preset(self, raw):
        preset = normalize(raw)
        index = self.engine_combo.findData(preset['provider'])
        if index < 0:
            raise ValueError('Движок не подключён. Сначала добавьте его в менеджере движков.')
        self.current_template, self.variants = deepcopy(preset), deepcopy(preset['variants'])
        self.preset_name.setText(preset['name'])
        self.engine_combo.setCurrentIndex(index)
        params = preset['parameters']
        if preset['provider'] == 'piper':
            self.model.setText(params['model_path'])
            self.length.setValue(params['length_scale'])
            self.noise.setValue(params['noise_scale'])
            self.noise_w.setValue(params['noise_w_scale'])
        elif preset['provider'] == 'edge_tts':
            idx = self.voice_combo.findData(params['voice'])
            if idx >= 0:
                self.voice_combo.setCurrentIndex(idx)
            else:
                self.voice_combo.setEditText(params['voice'])
            self.rate.setValue(int(params['rate'][:-1]))
            self.pitch.setValue(int(params['pitch'][:-2]))
        else:
            self.custom_voice.setText(params.get('voice', ''))
            self.custom_rate.setText(params.get('rate', '+0%'))
            self.custom_pitch.setText(params.get('pitch', '+0Hz'))
        self.volume.setValue(int(params['volume'][:-1]))
        self.normalize_audio.setChecked(preset['postprocess']['normalize_loudness'])
        self.trim.setChecked(preset['postprocess']['shorten_long_pauses'])
        self.format.setCurrentText(preset['export']['format'].upper())
        self.bitrate.setCurrentText(str(preset['export']['bitrate_kbps'])+' кбит/с')
        self.batch.setText(f'Создать все варианты пресета ({len(self.variants)})')
        self.engine_changed()

    def reload_presets(self):
        self.profile_combo.clear()
        self.profile_combo.addItem('Дмитрий · спокойный', DEFAULT)
        normal = deepcopy(DEFAULT)
        normal['name'], normal['parameters']['rate'] = 'Дмитрий · обычный', '+0%'
        self.profile_combo.addItem(normal['name'], normal)
        piper = normalize({'name':'Руслан · локальный', 'provider':'piper', 'parameters':{'model_path':'models/ru_RU-ruslan-medium.onnx'}})
        self.profile_combo.addItem(piper['name'], piper)
        for path in sorted((ROOT/'presets').glob('*.json')):
            try:
                preset = normalize(read_json(path))
                self.profile_combo.addItem(preset['name'], preset)
            except Exception as exc:
                self.log.appendPlainText(f'Пропущен пресет {path.name}: {exc}')

    def choose_preset(self, index):
        self.guarded(lambda: self.apply_preset(self.profile_combo.itemData(index)))

    def guarded(self, operation):
        try:
            return operation()
        except Exception as exc:
            QMessageBox.warning(self, 'Не удалось выполнить действие', str(exc))

    def import_preset(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Открыть пресет', str(ROOT/'presets'), 'Пресет JSON (*.json)')
        if path:
            self.guarded(lambda: self.apply_preset(read_json(path)))

    def save_preset(self):
        preset = self.current_preset()
        path, _ = QFileDialog.getSaveFileName(self, 'Сохранить пресет', str(ROOT/'presets'/(safe_name(preset['name'])+'.json')), 'Пресет JSON (*.json)')
        if path:
            def save():
                write_json(path, preset)
                self.reload_presets()
                self.status.setText('Пресет сохранён: ' + Path(path).name)
            self.guarded(save)

    def edit_variants(self):
        dialog = VariantsDialog(self, self.current_preset(), self.variants)
        if dialog.exec():
            variants = dialog.variants
            if dialog.selected:
                self.apply_preset(dialog.selected)
            self.variants = variants
            self.batch.setText(f'Создать все варианты пресета ({len(self.variants)})')

    def open_text(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Открыть текст', '', 'Текст (*.txt);;Все файлы (*)')
        if not path:
            return
        def load():
            raw = Path(path).read_bytes()
            for encoding in ('utf-8-sig', 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8', 'cp1251'):
                try:
                    text = raw.decode(encoding)
                    break
                except UnicodeError:
                    continue
            else:
                raise ValueError('Не удалось определить кодировку. Сохраните файл в UTF-8.')
            if self.editor.document().isModified() and self.editor.toPlainText().strip():
                answer = QMessageBox.question(self, 'Заменить текст?', 'Заменить текст в редакторе содержимым файла?')
                if answer != QMessageBox.StandardButton.Yes:
                    return
            self.editor.setPlainText(text)
            self.editor.document().setModified(False)
            self.filename.setText(Path(path).stem)
            self.status.setText('Текст загружен: ' + Path(path).name)
        self.guarded(load)

    def save_text(self):
        default_name = safe_name(self.filename.text().strip() or 'Текст') + '.txt'
        path, _ = QFileDialog.getSaveFileName(self, 'Сохранить текст', str(Path.home()/default_name), 'Текст UTF-8 (*.txt)')
        if path:
            def save():
                Path(path).write_text(self.editor.toPlainText(), encoding='utf-8')
                self.editor.document().setModified(False)
                self.status.setText('Текст сохранён: ' + Path(path).name)
            self.guarded(save)

    def output_folder(self, create=False):
        raw = self.output_dir.text().strip()
        if not raw:
            raise ValueError('Укажите папку для сохранения аудио.')
        folder = Path(raw).expanduser()
        if not folder.is_absolute():
            folder = ROOT / folder
        folder = folder.resolve()
        try:
            if folder.exists() and not folder.is_dir():
                raise ValueError('Путь для сохранения аудио не является папкой: ' + str(folder))
            if create:
                folder.mkdir(parents=True, exist_ok=True)
                probe = folder / f'.voice-studio-write-{os.getpid()}.tmp'
                try:
                    probe.write_bytes(b'')
                finally:
                    probe.unlink(missing_ok=True)
        except OSError as exc:
            raise ValueError('Нет доступа для записи в папку: ' + str(folder)) from exc
        return folder

    def choose_output(self):
        current = self.output_dir.text().strip()
        start = current if current and Path(current).expanduser().is_dir() else str(ROOT/'audio')
        path = QFileDialog.getExistingDirectory(self, 'Папка для аудио', start)
        if path:
            self.output_dir.setText(path)
            self.scan_audio()

    def output_dir_edited(self):
        try:
            folder = str(self.output_folder(create=False))
        except ValueError:
            return
        if self._scanned_dir != folder:
            self.scan_audio()

    def choose_model(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Выбрать модель Piper', str(ROOT/'models'), 'Модель ONNX (*.onnx)')
        if path:
            if not Path(path+'.json').is_file():
                QMessageBox.warning(self, 'Нет конфигурации модели', 'Рядом с моделью нужен файл с тем же именем и расширением .onnx.json.')
                return
            self.model.setText(path)
            index = self.engine_combo.findData('piper')
            if index >= 0:
                self.engine_combo.setCurrentIndex(index)
            self.engine_changed()
            self.status.setText('Модель Piper выбрана: ' + Path(path).name)

    def manage_engines(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Движки и голосовые модели')
        dialog.resize(650, 440)
        layout = QVBoxLayout(dialog)
        model = ROOT / LOCAL_MODEL_RELATIVE
        installed = model.is_file() and Path(str(model) + '.json').is_file()
        state = 'Модель Руслана установлена' if installed else 'Модель Руслана ещё не загружена'
        text = QLabel(
            'Microsoft Edge TTS\nГенерация через интернет (неофициальный сервис Microsoft); голоса выбираются в основном окне.\n\n'
            'Piper\nРаботает на компьютере без интернета после установки модели. ' + state + '.\n\n'
            'Другие движки\nПодключаются JSON-модулем, описывающим запуск локального .exe. Модель должна соответствовать своему движку.')
        text.setWordWrap(True)
        layout.addWidget(text)

        def download():
            dialog.accept()
            self.start_job({'kind': 'download'})

        layout.addWidget(button('Загрузить модель «Руслан» (~63 МБ)', download))
        layout.addWidget(button('Подключить модель Piper с диска', lambda: (dialog.accept(), self.choose_model())))

        def import_engine():
            path, _ = QFileDialog.getOpenFileName(dialog, 'Подключить движок', str(ROOT/'engines'), 'Модуль JSON (*.json)')
            if not path:
                return

            def load():
                manifest = engine_manifest(read_json(path))
                target = ROOT / 'engines' / (manifest['id'] + '.json')
                if target.exists():
                    answer = QMessageBox.question(
                        dialog, 'Заменить модуль движка?',
                        f'Модуль {manifest["id"]} уже подключён. Заменить его новым описанием?')
                    if answer != QMessageBox.StandardButton.Yes:
                        return
                write_json(target, manifest)
                self.reload_engines()
                index = self.engine_combo.findData(manifest['id'])
                if index >= 0:
                    self.engine_combo.setCurrentIndex(index)
                dialog.accept()
            self.guarded(load)

        layout.addWidget(button('Подключить другой движок из JSON', import_engine))
        layout.addWidget(button('Открыть папку модулей', lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(ROOT/'engines')))))
        layout.addStretch()
        layout.addWidget(button('Закрыть', dialog.accept))
        dialog.exec()

    def open_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Настройки и информация')
        dialog.resize(640, 430)
        layout = QVBoxLayout(dialog)
        mode = 'portable (рядом с приложением)' if is_portable() else 'пользовательская папка'
        info = QLabel(
            f'{APP_NAME} {APP_VERSION}\n'
            f'Лицензия: {LICENSE_SPDX} ({LICENSE_TITLE})\n'
            f'Папка данных: {ROOT}\n'
            f'Режим хранения: {mode}\n\n'
            'Сторонние компоненты описаны в THIRD_PARTY_NOTICES.md и папке licenses. '
            'Голосовая модель «Руслан» распространяется отдельно под CC BY-NC-SA 4.0.')
        info.setWordWrap(True)
        info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(info)
        cache = ROOT / 'data/cache'
        cache_label = QLabel()
        cache_label.setObjectName('muted')

        def refresh_cache():
            cache_label.setText('Кэш фрагментов синтеза: ' + human_size(folder_size(cache)))

        refresh_cache()
        layout.addWidget(cache_label)

        def clear_cache():
            if self.process and self.process.is_alive():
                QMessageBox.information(dialog, 'Идёт генерация', 'Дождитесь завершения или отмените текущее задание.')
                return
            answer = QMessageBox.question(
                dialog, 'Очистить кэш?',
                'Будут удалены сохранённые фрагменты синтеза в папке data/cache. Готовые аудиозаписи не изменятся.')
            if answer != QMessageBox.StandardButton.Yes:
                return
            shutil.rmtree(cache, ignore_errors=True)
            cache.mkdir(parents=True, exist_ok=True)
            refresh_cache()
            self.status.setText('Кэш фрагментов очищен')

        actions = QHBoxLayout()
        actions.addWidget(button('Очистить кэш', clear_cache))
        actions.addWidget(button('Открыть папку данных', lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(ROOT)))))
        actions.addStretch()
        layout.addLayout(actions)
        model = ROOT / LOCAL_MODEL_RELATIVE
        if not (model.is_file() and Path(str(model) + '.json').is_file()):
            def download():
                dialog.accept()
                self.start_job({'kind': 'download'})
            layout.addWidget(button('Загрузить модель «Руслан» (~63 МБ)', download))
        layout.addStretch()
        done = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        done.button(QDialogButtonBox.StandardButton.Close).setText('Закрыть')
        done.rejected.connect(dialog.reject)
        layout.addWidget(done)
        dialog.exec()

    def refresh_voices(self):
        self.start_job({'kind':'voices'})

    def ensure_models_available(self, profiles):
        """Check Piper models before starting a job; offer download/selection when missing."""
        checked = set()
        default_model = (ROOT / LOCAL_MODEL_RELATIVE).resolve()
        for preset in profiles:
            if preset.get('provider') != 'piper':
                continue
            raw = str(preset.get('parameters', {}).get('model_path', '')).strip()
            model = Path(raw).expanduser() if raw else ROOT / LOCAL_MODEL_RELATIVE
            if not model.is_absolute():
                model = ROOT / model
            key = str(model)
            if key in checked:
                continue
            checked.add(key)
            if model.is_file() and Path(str(model) + '.json').is_file():
                continue
            try:
                is_default = model.resolve() == default_model
            except OSError:
                is_default = model.name == default_model.name
            if is_default:
                answer = QMessageBox.question(
                    self, 'Модель Piper не установлена',
                    'Для локальной озвучки нужна модель «Руслан» (около 63 МБ, скачивается один раз).\n\nСкачать модель сейчас?',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes)
                if answer == QMessageBox.StandardButton.Yes:
                    self.start_job({'kind': 'download'})
                return False
            answer = QMessageBox.question(
                self, 'Модель Piper не найдена',
                f'Файл модели не найден:\n{model}\n\nВыбрать модель .onnx на диске?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes)
            if answer == QMessageBox.StandardButton.Yes:
                self.choose_model()
            return False
        return True

    def generate(self, preview=False):
        try:
            preset = self.current_preset()
            text = self.editor.toPlainText().strip()
            if preview:
                text = self.editor.textCursor().selectedText().replace('\u2029', '\n').strip() or preset.get('preview_text', '')
                if not text.strip():
                    QMessageBox.information(self, 'Нет текста для примера', 'Выделите текст в редакторе или добавьте preview_text в пресет.')
                    return
                if len(text) > 1500:
                    QMessageBox.information(self, 'Длинный пример', 'Для примера выделите не больше 1500 символов. Полный текст доступен через «Создать аудио».')
                    return
            if not text.strip():
                QMessageBox.information(self, 'Добавьте текст', 'Напишите текст или откройте TXT-файл.')
                return
            if not preview and self.batch.isChecked() and not self.variants:
                QMessageBox.information(self, 'Нет вариантов', 'Добавьте варианты или снимите галочку «Создать все варианты».')
                return
            profiles = self.variants if self.batch.isChecked() and not preview else [preset]
            if not self.ensure_models_available(profiles):
                return
            output_dir = str(ROOT/'data/previews') if preview else str(self.output_folder(create=True))
            name = self.filename.text().strip() or 'Озвучка'
            tasks = [{'text': text, 'preset': p, 'name': ('Пример · ' if preview else '') + name + (' · '+p['name'] if len(profiles)>1 else '')} for p in profiles]
            self.preview_job = bool(preview)
            self.start_job({'kind':'synthesis','tasks':tasks,'output_dir':output_dir})
        except Exception as exc:
            QMessageBox.warning(self, 'Проверьте настройки', str(exc))

    def scenes(self):
        if not self.editor.toPlainText().strip():
            QMessageBox.information(self, 'Добавьте текст', 'Сначала напишите текст в редакторе.')
            return
        try:
            current = self.current_preset()
            profiles = [current, *self.variants]
            for index in range(self.profile_combo.count()):
                candidate = self.profile_combo.itemData(index)
                if not any(candidate['name'] == p['name'] for p in profiles):
                    profiles.append(candidate)
            dialog = ScenesDialog(self, self.editor.toPlainText(), profiles)
            if dialog.exec():
                if not self.ensure_models_available([task['preset'] for task in dialog.tasks]):
                    return
                output_dir = str(self.output_folder(create=True))
                self.preview_job = False
                self.start_job({'kind':'synthesis','tasks':dialog.tasks,'combine':True,
                    'name':self.filename.text().strip() or 'Составная запись','output_dir':output_dir})
        except Exception as exc:
            QMessageBox.warning(self, 'Проверьте настройки', str(exc))

    def busy(self, value):
        for widget in (self.generate_button, self.preview_button, self.scenes_button, self.engine_combo):
            widget.setEnabled(not value)
        self.cancel_button.setEnabled(value)

    def start_job(self, job):
        if self.process and self.process.is_alive():
            QMessageBox.information(self, 'Генерация выполняется', 'Дождитесь завершения или отмените текущее задание.')
            return
        if job['kind'] != 'synthesis':
            self.preview_job = False
        self.player.stop()
        self.progress.setValue(0)
        self.status.setText('Подготовка…')
        self.finished_event = False
        context = mp.get_context('spawn')
        self.events, self.cancel_event = context.Queue(), context.Event()
        self.process = context.Process(target=worker_entry, args=(job, str(ROOT), self.events, self.cancel_event), daemon=False)
        self.process.start()
        self.busy(True)
        self.save_state()

    def cancel(self):
        if self.cancel_event:
            self.cancel_event.set()
            self.status.setText('Остановка… Готовые фрагменты останутся в кэше.')
            self.cancel_button.setEnabled(False)

    def poll(self):
        if self.events is None:
            return
        for _ in range(100):
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            kind = event[0]
            if kind == 'log':
                self.log.appendPlainText(event[1])
                with (ROOT/'data/logs/session.log').open('a', encoding='utf-8') as f:
                    f.write(event[1]+'\n')
            elif kind == 'progress':
                self.progress.setValue(event[1])
                self.status.setText(event[2])
            elif kind == 'status':
                self.status.setText(event[1])
            elif kind == 'result':
                self.add_result(event[1], select=True)
            elif kind == 'model':
                try:
                    shown = str(Path(event[1]).relative_to(ROOT))
                except ValueError:
                    shown = str(event[1])
                self.model.setText(shown)
                self.status.setText('Модель Руслана готова. Локальный движок Piper доступен.')
                self.progress.setValue(100)
            elif kind == 'voices':
                self.voices = sorted([(f"{v['FriendlyName']}", v['ShortName']) for v in event[1]],
                                     key=lambda item: (not item[1].startswith('ru-'), item[0]))
                self.fill_voices()
                try:
                    write_json(ROOT/'data/voices.json', self.voices)
                except Exception:
                    pass
                self.status.setText(f'Доступно голосов: {len(self.voices)}')
            elif kind in ('done', 'cancelled', 'error'):
                self.finished_event = True
                if kind == 'cancelled':
                    self.status.setText('Остановлено. Готовые фрагменты сохранены.')
                elif kind == 'error':
                    self.status.setText('Не удалось завершить: ' + event[1][:200])
                    self.log.appendPlainText(event[1])
                    self.tabs.setCurrentIndex(1)
                else:
                    if self.preview_job:
                        self.play_selected()
                        self.preview_job = False
                self.busy(False)
        if self.process and not self.process.is_alive():
            self.process.join(timeout=0)
            # A final queue flush may arrive just after the process exits.
            if not self.finished_event:
                self.status.setText('Задание завершилось без результата. Подробности — в журнале.')
                self.busy(False)
            self.process = None

    def add_result(self, path, select=False):
        for index in range(self.results.count()):
            if self.results.item(index).data(Qt.ItemDataRole.UserRole) == path:
                if select:
                    self.results.setCurrentRow(index)
                return
        item = QListWidgetItem(Path(path).name)
        item.setData(Qt.ItemDataRole.UserRole, path)
        item.setToolTip(path)
        self.results.addItem(item)
        if select:
            self.results.setCurrentItem(item)
            self.tabs.setCurrentIndex(0)

    def scan_audio(self):
        try:
            folder = self.output_folder(create=False)
        except ValueError:
            return
        self.player.stop()
        self.player.setSource(QUrl())
        self.seek.setRange(0, 0)
        self.seek.setValue(0)
        self.player_time.setText('00:00 / 00:00')
        self.results.clear()
        files = []
        if folder.is_dir():
            try:
                files = sorted([*folder.glob('*.mp3'), *folder.glob('*.wav')], key=lambda p: p.stat().st_mtime)
            except OSError:
                files = []
        for path in files[-100:]:
            self.add_result(str(path))
        self._scanned_dir = str(folder)

    def play_selected(self):
        item = self.results.currentItem()
        if item:
            self.player.setSource(QUrl.fromLocalFile(item.data(Qt.ItemDataRole.UserRole)))
            self.player.play()

    def toggle_play(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        elif self.player.source().isEmpty() or (self.results.currentItem() and self.player.source().toLocalFile()!=self.results.currentItem().data(Qt.ItemDataRole.UserRole)):
            self.play_selected()
        else:
            self.player.play()

    def duration_changed(self, duration):
        self.seek.setRange(0, duration)
        self.position_changed(self.player.position())

    def position_changed(self, position):
        if not self.seek.isSliderDown():
            self.seek.setValue(position)
        def stamp(ms):
            seconds = ms//1000
            return f'{seconds//60:02d}:{seconds%60:02d}'
        self.player_time.setText(stamp(position)+' / '+stamp(self.player.duration()))

    def open_folder(self):
        item = self.results.currentItem()
        if item:
            folder = Path(item.data(Qt.ItemDataRole.UserRole)).parent
        else:
            try:
                folder = self.output_folder(create=True)
            except ValueError as exc:
                QMessageBox.warning(self, 'Папка недоступна', str(exc))
                return
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            QMessageBox.warning(self, 'Папка недоступна', 'Не удалось открыть папку: ' + str(folder))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def save_state(self):
        try:
            write_json(ROOT/'data/state.json', {'preset': self.current_preset(), 'text': self.editor.toPlainText(),
                'output_dir': self.output_dir.text().strip(), 'root': str(ROOT),
                'filename': self.filename.text(), 'batch': self.batch.isChecked()})
        except Exception as exc:
            self.log.appendPlainText('Не удалось сохранить состояние: ' + str(exc))

    def restore_output_dir(self, state):
        default = ROOT / 'audio'
        raw = str(state.get('output_dir') or '').strip()
        if not raw:
            return str(default)
        candidate = Path(raw).expanduser()
        saved_root = state.get('root')
        if saved_root:
            try:
                relative = candidate.resolve().relative_to(Path(saved_root).resolve())
                return str((ROOT / relative).resolve())
            except (ValueError, OSError):
                pass
        if not candidate.is_absolute():
            return str((ROOT / candidate).resolve())
        return str(candidate) if candidate.is_dir() else str(default)

    def load_state(self):
        try:
            state = read_json(ROOT/'data/state.json')
            self.apply_preset(state['preset'])
            self.editor.setPlainText(state.get('text', ''))
            self.filename.setText(state.get('filename', 'Моя озвучка'))
            self.output_dir.setText(self.restore_output_dir(state))
            self.batch.setChecked(bool(state.get('batch', False)))
        except Exception:
            self.apply_preset(DEFAULT)
            self.output_dir.setText(str(ROOT / 'audio'))
        self.editor.document().setModified(False)

    def closeEvent(self, event):
        if self.process and self.process.is_alive():
            answer = QMessageBox.question(self, 'Задание выполняется', 'Остановить задание и закрыть приложение?')
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.cancel_event.set()
            self.process.join(timeout=4)
            if self.process.is_alive():
                self.process.terminate()
                self.process.join(timeout=2)
        self.save_state()
        self.player.stop()
        event.accept()


def install_excepthook():
    def hook(exc_type, exc, tb):
        text = ''.join(traceback.format_exception(exc_type, exc, tb))
        try:
            log_dir = ROOT / 'data/logs'
            log_dir.mkdir(parents=True, exist_ok=True)
            with (log_dir / 'session.log').open('a', encoding='utf-8') as handle:
                handle.write(text + '\n')
        except OSError:
            pass
        try:
            QMessageBox.critical(None, APP_NAME + ' — ошибка',
                                 f'Произошла непредвиденная ошибка:\n{exc}\n\nПодробности сохранены в data/logs/session.log.')
        except Exception:
            pass
    sys.excepthook = hook


def main():
    mp.freeze_support()
    if '--version' in sys.argv:
        print(f'{APP_NAME} {APP_VERSION} ({LICENSE_SPDX})')
        return 0
    (ROOT / 'data').mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    # Explicit system font registration also supports headless layout checks.
    system_fonts = Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'
    for name in ('segoeui.ttf', 'segoeuib.ttf'):
        path = system_fonts/name
        if path.is_file():
            QFontDatabase.addApplicationFont(str(path))
    app.setFont(QFont('Segoe UI', 10))
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName('VoiceStudio')
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    app.setWindowIcon(icon())
    lock = QLockFile(str(ROOT / 'data' / 'voice-studio.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.warning(None, APP_NAME, 'Voice Studio уже запущен. Закройте другое окно приложения и попробуйте снова.')
        return 0
    install_excepthook()
    window = MainWindow()
    window._instance_lock = lock
    if '--demo' in sys.argv and not window.editor.toPlainText():
        window.editor.setPlainText(EXAMPLE)
    window.show()
    return app.exec()


if __name__ == '__main__':
    mp.freeze_support()
    if '--version' in sys.argv:
        print(f'{APP_NAME} {APP_VERSION} ({LICENSE_SPDX})')
        raise SystemExit(0)
    if '--verify-installation' in sys.argv:
        from verify import run
        raise SystemExit(run(ROOT, packaged=True))
    raise SystemExit(main())
