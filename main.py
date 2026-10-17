import sys
import os
import re
import soundfile as sf
import threading
import time
import ctypes
from ctypes import wintypes
from pathlib import Path
from datetime import datetime
import numpy as np
import soundcard as sc
from PySide6.QtCore import Qt, QProcess, QSettings, QTimer, QObject, Signal
from PySide6.QtGui import QPainter, QColor, QIcon
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QComboBox, QLabel, QFileDialog, QMessageBox, QLineEdit, QFrame, QSizePolicy, QCheckBox, QScrollArea)

RATE = 48000
BLOCK = 2048

def worker_main(device_id, loopback, output_path, status_path, sample_rate, bits, gain):
    def report(message):
        with open(status_path, "a", encoding="utf-8") as stream:
            stream.write(message + "\n")
            stream.flush()
    stop = threading.Event()
    pause = threading.Event()
    command_path = output_path + ".cmd.tmp"
    level_path = output_path + ".level.tmp"
    last_level = 0.0
    def commands():
        offset = 0
        while not stop.is_set():
            try:
                with open(command_path, "r", encoding="utf-8") as stream:
                    stream.seek(offset)
                    lines = stream.readlines()
                    offset = stream.tell()
                for line in lines:
                    command = line.strip()
                    if command == "STOP":
                        stop.set()
                        return
                    if command == "PAUSE":
                        pause.set()
                    if command == "RESUME":
                        pause.clear()
            except OSError:
                pass
            time.sleep(0.1)
    threading.Thread(target=commands, daemon=True).start()
    try:
        sources = sc.all_microphones(include_loopback=True)
        device = next((s for s in sources if str(s.id) == device_id and bool(s.isloopback) == loopback), None)
        if device is None:
            raise RuntimeError("Dispositivo desconectado ou não encontrado. Atualize a lista de fontes.")
        subtype = "FLOAT" if bits == 32 else ("PCM_24" if bits == 24 else "PCM_16")
        with sf.SoundFile(output_path, mode="w", samplerate=sample_rate, channels=2, format="WAV", subtype=subtype) as wav:
            with device.recorder(samplerate=sample_rate, channels=2, blocksize=BLOCK) as recorder:
                report("READY")
                while not stop.is_set():
                    samples = recorder.record(numframes=BLOCK)
                    if pause.is_set():
                        continue
                    amplified = np.asarray(samples, dtype=np.float32) * gain
                    if bits != 32:
                        amplified = np.clip(amplified, -1.0, 1.0)
                    wav.write(amplified)
                    now = time.monotonic()
                    if now - last_level > 0.12:
                        with open(level_path, 'w', encoding='ascii') as meter_file:
                            meter_file.write(str(float(np.max(np.abs(samples)))))
                        last_level = now
        report("DONE")
    except Exception as exc:
        report("ERROR:" + str(exc).replace("\n", " "))
        sys.exit(1)

class LevelMeter(QWidget):
    def __init__(self):
        super().__init__()
        self.levels = [0.0] * 48
        self.setMinimumHeight(65)
    def push(self, value):
        self.levels = self.levels[1:] + [max(0.0, min(1.0, value))]
        self.update()
    def reset(self):
        self.levels = [0.0] * 48
        self.update()
    def paintEvent(self, event):
        p = QPainter(self)
        p.setPen(Qt.NoPen)
        width = self.width() / len(self.levels)
        for i, level in enumerate(self.levels):
            if level > 0.002:
                p.setBrush(QColor("#f44f76") if level > 0.8 else QColor("#649bff"))
                height = max(2, int(level * (self.height() - 8)))
                p.drawRoundedRect(int(i*width), (self.height()-height)//2, max(2, int(width-3)), height, 2, 2)
        p.end()

class DeviceLoader(QObject):
    loaded = Signal(object)
    failed = Signal(str)
    def run(self):
        def job():
            try:
                self.loaded.emit([(str(d.id), bool(d.isloopback), d.name) for d in sc.all_microphones(include_loopback=True)])
            except Exception as exc:
                self.failed.emit(str(exc))
        threading.Thread(target=job, daemon=True).start()

class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("window")
        self.setWindowTitle("SimpleRecorder")
        icon_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "assets" / "SimpleRecorder.png"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.setMinimumSize(1050, 700)
        self.resize(1440, 980)
        self.settings = QSettings("SimpleRecorder", "SimpleRecorder")
        self.devices = []
        self.process = None
        self.started_at = None
        self.pause_at = None
        self.pause_total = 0
        self.output_path = None
        self.last_error = None
        self.stopping = False
        self.status_path = None
        self.command_path = None
        self.status_offset = 0
        self.loader = DeviceLoader()
        self.loader.loaded.connect(self.on_devices)
        self.loader.failed.connect(self.on_device_error)
        self.build()
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.tick)
        self.refresh()

    def build(self):
        self.setStyleSheet("""
        QWidget#window { background:#0b1422; color:#edf3ff; font-family:'Segoe UI'; font-size:13px; }
        QFrame#card { background:#101e31; border:1px solid #2b415c; border-radius:14px; }
        QLabel { color:#eaf1ff; background:transparent; border:none; }
        QLabel#brand { font-size:30px; font-weight:800; }
        QLabel#muted { color:#a5b9d6; font-size:12px; }
        QLabel#heading { font-size:17px; font-weight:700; color:#f1f5ff; }
        QLabel#field { color:#c5d5ee; font-size:12px; }
        QLabel#timer { font-size:48px; font-weight:800; }
        QLineEdit, QComboBox { background:#0b1728; color:#f5f8ff; border:1px solid #45617f;
          border-radius:9px; padding:5px 12px; min-height:40px; }
        QComboBox::drop-down { border:0; width:26px; }
        QComboBox QAbstractItemView { background:#17273b; color:#fff; selection-background-color:#365b89; }
        QPushButton { background:#1b2c44; color:#f3f7ff; border:1px solid #38506e;
          border-radius:10px; padding:7px 14px; min-height:37px; font-weight:600; }
        QPushButton:hover { background:#2c4667; }
        QPushButton:disabled { background:#142236; color:#687d99; border-color:#243951; }
        QPushButton#record { background:#f12d5b; border:1px solid #f12d5b; color:#fff; font-size:15px; }
        QPushButton#record:hover { background:#ff4670; }
        QCheckBox { color:#bed0e9; spacing:9px; }
        QCheckBox::indicator { width:18px; height:18px; }
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        canvas = QWidget()
        canvas.setObjectName("window")
        root = QVBoxLayout(canvas)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(16)
        scroll.setWidget(canvas)
        outer.addWidget(scroll)

        header = QHBoxLayout()
        header.setSpacing(16)
        logo = QLabel("◉")
        logo.setAlignment(Qt.AlignCenter)
        logo.setFixedSize(65, 65)
        logo.setStyleSheet("background:#18273c;color:#ff527e;font-size:38px;border:1px solid #3b5474;border-radius:15px;")
        header.addWidget(logo)
        brand = QVBoxLayout()
        brand.setSpacing(2)
        brand.addWidget(self.label("SimpleRecorder", "brand"))
        brand.addWidget(self.label("Gravador de áudio para Windows", "muted"))
        header.addLayout(brand)
        header.addStretch()
        self.settings_button = QPushButton("⚙  Configurações")
        self.settings_button.clicked.connect(self.show_settings)
        header.addWidget(self.settings_button)
        root.addLayout(header)

        top = QHBoxLayout()
        top.setSpacing(12)
        source_card, source_layout = self.card()
        source_layout.addWidget(self.label("1. Fonte de áudio", "heading"))
        source_layout.addWidget(self.label("Escolha o que deseja gravar.", "muted"))
        self.source = QComboBox()
        source_layout.addWidget(self.source)
        self.refresh_button = QPushButton("↻  Atualizar fontes")
        self.refresh_button.clicked.connect(self.refresh)
        source_layout.addWidget(self.refresh_button)
        top.addWidget(source_card, 1)

        filter_card, filter_layout = self.card()
        filter_layout.addWidget(self.label("2. Filtro de janela (opcional)", "heading"))
        filter_layout.addWidget(self.label("Captura por aplicativo exige o motor WASAPI por processo.", "muted"))
        self.filter_checkbox = QCheckBox("Ativar filtro de janela")
        self.filter_checkbox.toggled.connect(self.toggle_window_mode)
        self.filter_checkbox.setToolTip("Grava apenas o processo selecionado e seus processos filhos.")
        filter_layout.addWidget(self.filter_checkbox)
        self.window_combo = QComboBox()
        self.window_combo.addItem("Ative o filtro para escolher um aplicativo")
        self.window_combo.setEnabled(False)
        self.window_refresh = QPushButton("Atualizar janelas")
        self.window_refresh.clicked.connect(self.refresh_windows)
        filter_layout.addWidget(self.window_refresh)
        filter_layout.addWidget(self.window_combo)
        top.addWidget(filter_card, 1)
        root.addLayout(top)
        source_card.setMinimumHeight(210)
        filter_card.setMinimumHeight(210)

        destinations = QHBoxLayout()
        destinations.setSpacing(12)
        folder_card, folder_layout = self.card()
        folder_layout.addWidget(self.label("3. Destino das gravações", "heading"))
        folder_layout.addWidget(self.label("Escolha onde os arquivos serão salvos.", "muted"))
        folder_row = QHBoxLayout()
        initial = str(Path.home() / "Music")
        if not Path(initial).is_dir():
            initial = str(Path.home())
        self.folder = QLineEdit(str(self.settings.value("folder", initial)))
        self.folder.editingFinished.connect(self.persist_folder)
        folder_row.addWidget(self.folder, 1)
        browse = QPushButton("Escolher pasta")
        browse.clicked.connect(self.choose_folder)
        folder_row.addWidget(browse)
        folder_layout.addLayout(folder_row)
        destinations.addWidget(folder_card, 3)

        filename_card, filename_layout = self.card()
        filename_layout.addWidget(self.label("Nome do arquivo", "heading"))
        filename_layout.addWidget(self.label("Data e hora serão adicionadas automaticamente.", "muted"))
        self.filename = QLineEdit("Gravacao")
        filename_layout.addWidget(self.filename)
        destinations.addWidget(filename_card, 2)
        root.addLayout(destinations)
        folder_card.setMinimumHeight(170)
        filename_card.setMinimumHeight(170)

        quality_card, quality = self.card()
        quality.addWidget(self.label("4. Qualidade e formato", "heading"))
        quality.addWidget(self.label("Defina a qualidade da gravação.", "muted"))
        quality_row = QHBoxLayout()
        quality_row.setSpacing(12)
        self.format_combo = QComboBox()
        self.format_combo.addItem("WAV (sem compressão)", "WAV")
        options = (
            ("Formato", "format_combo", None, 0),
            ("Frequência (Sample Rate)", "rate_combo",
                [("44,1 kHz",44100),("48 kHz",48000),("96 kHz",96000),("192 kHz",192000),("384 kHz",384000)], 1),
            ("Profundidade (Bit Depth)", "bits_combo",
                [("16-bit PCM",16),("24-bit PCM",24),("32-bit Float",32)], 2),
            ("Canais", "channels_combo", [("Estéreo",2)], 0),
            ("Ganho de entrada", "gain_combo",
                [("0 dB (Original)",1.0),("+6 dB",2.0),("+12 dB",4.0),("+18 dB",8.0)], 0),
        )
        for title, attr, choices, default in options:
            column = QVBoxLayout()
            column.setSpacing(8)
            column.addWidget(self.label(title, "field"))
            if attr == "format_combo":
                combo = self.format_combo
            else:
                combo = QComboBox()
                for item, value in choices:
                    combo.addItem(item, value)
                combo.setCurrentIndex(default)
                setattr(self, attr, combo)
            combo.setMinimumHeight(50)
            combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            column.addWidget(combo)
            quality_row.addLayout(column, 1)
        quality.addLayout(quality_row)
        quality_card.setMinimumHeight(195)
        root.addWidget(quality_card)

        meter_card, meter_layout = self.card()
        meter_header = QHBoxLayout()
        meter_title = QVBoxLayout()
        meter_title.addWidget(self.label("Nível de áudio", "heading"))
        meter_title.addWidget(self.label("Volume em tempo real da fonte selecionada.", "muted"))
        meter_header.addLayout(meter_title)
        meter_header.addStretch()
        self.timer_label = self.label("00:00:00", "timer")
        meter_header.addWidget(self.timer_label)
        meter_layout.addLayout(meter_header)
        self.meter = LevelMeter()
        self.meter.setMinimumHeight(105)
        meter_layout.addWidget(self.meter)
        self.audio_level = self.label("Sem sinal de áudio", "muted")
        meter_layout.addWidget(self.audio_level)
        meter_card.setMinimumHeight(230)
        root.addWidget(meter_card)

        controls = QHBoxLayout()
        controls.setSpacing(12)
        self.record_button = QPushButton("●  Iniciar gravação")
        self.record_button.setObjectName("record")
        self.record_button.clicked.connect(self.record)
        controls.addWidget(self.record_button, 3)
        self.pause_button = QPushButton("Ⅱ  Pausar")
        self.pause_button.clicked.connect(self.toggle_pause)
        controls.addWidget(self.pause_button, 2)
        self.stop_button = QPushButton("■  Finalizar")
        self.stop_button.clicked.connect(self.stop)
        controls.addWidget(self.stop_button, 2)
        self.open_folder_button = QPushButton("Abrir pasta")
        self.open_folder_button.clicked.connect(self.open_folder)
        controls.addWidget(self.open_folder_button, 2)
        root.addLayout(controls)
        self.status = self.label("●  Pronto para gravar", "muted")
        root.addWidget(self.status)
        root.addStretch()
        self.set_idle()

    def toggle_window_mode(self, enabled):
        self.window_combo.setEnabled(enabled)
        self.source.setEnabled(not enabled and bool(self.devices))
        if enabled:
            self.refresh_windows()

    def refresh_windows(self):
        self.window_combo.clear()
        if sys.platform != "win32":
            self.window_combo.addItem("Disponível apenas no Windows")
            return
        user32 = ctypes.windll.user32
        entries = []
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def callback(hwnd, lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length < 2:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, len(buffer))
            title = buffer.value.strip()
            if not title or title == "SimpleRecorder":
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value:
                entries.append((title, int(pid.value)))
            return True
        user32.EnumWindows(callback_type(callback), 0)
        seen = set()
        for title, pid in sorted(entries, key=lambda entry: entry[0].lower()):
            if pid not in seen:
                seen.add(pid)
                self.window_combo.addItem(f"{title} (PID {pid})", pid)
        if not seen:
            self.window_combo.addItem("Nenhuma janela disponível")

    def native_capture_executable(self):
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        return base / "native" / "ProcessCapture.exe"

    def show_settings(self):
        QMessageBox.information(self, "Configurações", "Ajuste formato, frequência, profundidade e ganho na seção Qualidade e formato.")

    def open_folder(self):
        import subprocess
        directory = Path(self.folder.text().strip()).expanduser()
        if directory.is_dir():
            subprocess.Popen(["explorer.exe", str(directory)])
        else:
            QMessageBox.warning(self, "Pasta", "A pasta selecionada não existe.")

    def card(self):
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 20, 18, 22)
        layout.setSpacing(13)
        return card, layout

    def label(self, text, name):
        widget = QLabel(text)
        widget.setObjectName(name)
        if name == "heading":
            widget.setMinimumHeight(30)
            widget.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        elif name == "muted":
            widget.setMinimumHeight(26)
        return widget

    def persist_folder(self):
        self.settings.setValue("folder", self.folder.text().strip())

    def choose_folder(self):
        start = self.folder.text() if Path(self.folder.text()).is_dir() else str(Path.home())
        selected = QFileDialog.getExistingDirectory(self, "Escolher pasta", start)
        if selected:
            self.folder.setText(selected)
            self.persist_folder()

    def refresh(self):
        if self.process and self.process.state() != QProcess.NotRunning:
            return
        self.source.clear()
        self.source.addItem("Procurando fontes...")
        self.source.setEnabled(False)
        self.filter_checkbox.setEnabled(False)
        self.window_combo.setEnabled(False)
        self.window_refresh.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.record_button.setEnabled(False)
        self.loader.run()

    def on_devices(self, devices):
        self.devices = devices
        self.source.clear()
        for device_id, loopback, name in devices:
            self.source.addItem(("Áudio do sistema  —  " if loopback else "Microfone / Entrada  —  ") + name)
        if not devices:
            self.source.addItem("Nenhuma fonte de áudio disponível")
        self.source.setEnabled(bool(devices))
        self.refresh_button.setEnabled(True)
        self.record_button.setEnabled(bool(devices))

    def on_device_error(self, error):
        self.devices = []
        self.source.clear()
        self.source.addItem("Erro ao carregar fontes")
        self.refresh_button.setEnabled(True)
        self.status.setText("Falha na detecção de áudio")
        QMessageBox.warning(self, "Fontes de áudio", error)

    def set_idle(self):
        self.record_button.setEnabled(bool(self.devices) or self.filter_checkbox.isChecked())
        self.pause_button.setEnabled(False)
        self.stop_button.setEnabled(False)
        self.pause_button.setText("Pausar")
        self.source.setEnabled(bool(self.devices) and not self.filter_checkbox.isChecked())
        self.refresh_button.setEnabled(True)
        self.filter_checkbox.setEnabled(True)
        self.window_combo.setEnabled(self.filter_checkbox.isChecked())
        self.window_refresh.setEnabled(True)
        self.folder.setEnabled(True)
        self.filename.setEnabled(True)
        for combo in (self.rate_combo, self.bits_combo, self.gain_combo, self.format_combo, self.channels_combo):
            combo.setEnabled(True)

    def record(self):
        index = self.source.currentIndex()
        isolated = self.filter_checkbox.isChecked()
        if isolated:
            pid = self.window_combo.currentData()
            if not isinstance(pid, int) or pid <= 0:
                QMessageBox.warning(self, "Aplicativo", "Selecione uma janela válida.")
                return
            helper = self.native_capture_executable()
            if not helper.is_file():
                QMessageBox.warning(self, "Motor indisponível", "O gravador de processos não foi incluído na compilação.")
                return
        elif index < 0 or index >= len(self.devices):
            return
        directory = Path(self.folder.text().strip()).expanduser()
        if not directory.is_dir():
            QMessageBox.warning(self, "Pasta inválida", "Escolha uma pasta existente para salvar os arquivos.")
            return
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", self.filename.text().strip()).strip(" .") or "Gravacao"
        path = directory / f"{name}_{datetime.now():%Y-%m-%d_%H-%M-%S}.wav"
        if path.exists():
            QMessageBox.warning(self, "Arquivo existente", "Já existe um arquivo com esse nome.")
            return
        self.persist_folder()
        self.output_path = str(path)
        self.status_path = str(path) + ".status.tmp"
        self.level_path = str(path) + ".level.tmp"
        self.meter.reset()
        self.command_path = str(path) + ".cmd.tmp"
        Path(self.command_path).write_text("", encoding="utf-8")
        self.status_offset = 0
        Path(self.status_path).write_text("", encoding="utf-8")
        self.last_error = None
        self.stopping = False
        self.timer_label.setText("00:00:00")
        self.started_at = None
        self.pause_at = None
        self.pause_total = 0
        self.record_button.setEnabled(False)
        self.pause_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.source.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.folder.setEnabled(False)
        self.filename.setEnabled(False)
        for combo in (self.rate_combo, self.bits_combo, self.gain_combo):
            combo.setEnabled(False)
        self.status.setText("Conectando ao dispositivo...")
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.SeparateChannels)
        self.poller = QTimer(self)
        self.poller.timeout.connect(self.poll_status)
        self.poller.timeout.connect(self.poll_level)
        self.poller.start(150)
        self.process.readyReadStandardError.connect(self.read_error)
        self.process.finished.connect(self.process_finished)
        if isolated:
            executable = str(helper)
            arguments = [str(pid), self.output_path, self.status_path, self.command_path,
                         str(self.rate_combo.currentData()), str(self.bits_combo.currentData()),
                         str(self.gain_combo.currentData()), self.level_path]
        else:
            device_id, loopback, _ = self.devices[index]
            executable = sys.executable
            arguments = ["--capture", device_id, "1" if loopback else "0", self.output_path,
                         self.status_path, str(self.rate_combo.currentData()),
                         str(self.bits_combo.currentData()), str(self.gain_combo.currentData())]
            if not getattr(sys, "frozen", False):
                arguments.insert(0, str(Path(__file__).resolve()))
        self.process.start(executable, arguments)
        QTimer.singleShot(10000, self.check_start_timeout)

    def poll_status(self):
        try:
            with open(self.status_path, "r", encoding="utf-8") as stream:
                stream.seek(self.status_offset)
                data = stream.read()
                self.status_offset = stream.tell()
        except OSError:
            return
        for line in data.splitlines():
            if line == "READY":
                self.started_at = datetime.now()
                self.status.setText("●  Gravando")
                self.pause_button.setEnabled(True)
                self.clock.start(250)
            elif line.startswith("ERROR:"):
                self.last_error = line[6:]
            elif line == "DONE":
                self.status.setText("Finalizando arquivo...")

    def poll_level(self):
        if not self.started_at or self.pause_at:
            self.meter.push(0.0)
            self.audio_level.setText("Sem sinal de áudio")
            return
        try:
            level = float(Path(self.level_path).read_text(encoding="ascii"))
        except (ValueError, OSError):
            level = 0.0
        self.meter.push(level)
        self.audio_level.setText("Sinal detectado" if level > 0.002 else "Sem sinal de áudio")

    def read_error(self):
        if self.process:
            self.process.readAllStandardError()

    def check_start_timeout(self):
        if self.process and self.process.state() != QProcess.NotRunning and not self.started_at and not self.stopping:
            self.last_error = "A fonte de áudio não respondeu em 10 segundos. Tente outra fonte ou verifique o driver."
            self.process.kill()

    def tick(self):
        if not self.started_at:
            return
        now = self.pause_at or datetime.now()
        seconds = max(0, int((now - self.started_at).total_seconds() - self.pause_total))
        self.timer_label.setText(f"{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}")

    def send_command(self, command):
        with open(self.command_path, "a", encoding="utf-8") as stream:
            stream.write(command + "\n")

    def toggle_pause(self):
        if not self.process or self.process.state() == QProcess.NotRunning:
            return
        if self.pause_at:
            self.pause_total += (datetime.now() - self.pause_at).total_seconds()
            self.pause_at = None
            self.send_command("RESUME")
            self.pause_button.setText("Pausar")
            self.status.setText("●  Gravando")
        else:
            self.pause_at = datetime.now()
            self.send_command("PAUSE")
            self.pause_button.setText("Continuar")
            self.status.setText("Pausado")
        self.tick()

    def stop(self):
        if not self.process:
            return
        self.stopping = True
        self.stop_button.setEnabled(False)
        self.pause_button.setEnabled(False)
        self.status.setText("Finalizando arquivo...")
        self.send_command("STOP")
        QTimer.singleShot(5000, self.force_stop_if_needed)

    def force_stop_if_needed(self):
        if self.process and self.process.state() != QProcess.NotRunning:
            self.last_error = "O driver não encerrou a captura no prazo. O arquivo pode estar incompleto."
            self.process.kill()

    def process_finished(self, code, status):
        self.poll_status()
        self.poller.stop()
        try:
            Path(self.status_path).unlink(missing_ok=True)
            Path(self.command_path).unlink(missing_ok=True)
            Path(self.level_path).unlink(missing_ok=True)
        except OSError:
            pass
        self.clock.stop()
        self.meter.reset()
        self.audio_level.setText("Sem sinal de áudio")
        self.set_idle()
        if self.last_error or code != 0:
            self.status.setText("Erro de captura")
            QMessageBox.warning(self, "Falha na gravação",
                self.last_error or "O processo de captura foi encerrado inesperadamente.")
        else:
            self.status.setText("✓  Arquivo salvo")
            QMessageBox.information(self, "Gravação salva", "Arquivo salvo em:\n" + self.output_path)
        self.process.deleteLater()
        self.process = None

    def closeEvent(self, event):
        if self.process and self.process.state() != QProcess.NotRunning:
            self.process.kill()
            self.process.waitForFinished(2000)
        self.persist_folder()
        event.accept()

if __name__ == "__main__":
    if len(sys.argv) >= 9 and sys.argv[1] == "--capture":
        worker_main(sys.argv[2], sys.argv[3] == "1", sys.argv[4], sys.argv[5], int(sys.argv[6]), int(sys.argv[7]), float(sys.argv[8]))
    else:
        app = QApplication(sys.argv)
        app.setApplicationName("SimpleRecorder")
        window = Window()
        window.show()
        sys.exit(app.exec())
