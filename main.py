import sys
import os
import re
import soundfile as sf
import threading
import time
from pathlib import Path
from datetime import datetime
import numpy as np
import soundcard as sc
from PySide6.QtCore import Qt, QProcess, QSettings, QTimer, QObject, Signal
from PySide6.QtGui import QPainter, QColor
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QComboBox, QLabel, QFileDialog, QMessageBox, QLineEdit, QFrame, QSizePolicy)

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
        self.setMinimumSize(800, 930)
        self.resize(900, 990)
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
        QWidget#window { background-color:#0d111a; color:#e9eef9; font-family:'Segoe UI'; font-size:13px; }
        QFrame#card { background-color:#192233; border:1px solid #2c3950; border-radius:16px; }
        QLabel { color:#e9eef9; background:transparent; border:none; }
        QLabel#brand { font-size:27px; font-weight:700; }
        QLabel#muted { color:#9baac4; font-size:12px; }
        QLabel#heading { color:#9aadd0; font-size:11px; font-weight:700; }
        QLabel#timer { font-size:44px; font-weight:700; }
        QLineEdit, QComboBox { background-color:#0f1726; color:#f1f5ff;
            border:1px solid #3b4b67; border-radius:8px; padding:9px 12px; min-height:26px; }
        QComboBox::drop-down { border:none; width:26px; }
        QComboBox QAbstractItemView { background:#192233; color:white; selection-background-color:#40577a; }
        QPushButton { background-color:#29374d; color:#f0f4fc; border:1px solid #3b4d68;
            border-radius:9px; padding:11px 15px; font-weight:600; min-height:23px; }
        QPushButton:hover { background-color:#394e6c; }
        QPushButton:disabled { background-color:#1d2838; color:#71809a; border-color:#2b3547; }
        QPushButton#record { background-color:#e84868; border-color:#e84868; color:white; }
        QPushButton#record:hover { background-color:#fa5c7b; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 26, 28, 26)
        root.setSpacing(26)
        title = QHBoxLayout()
        brand = QVBoxLayout()
        brand.setSpacing(5)
        brand.addWidget(self.label("●  SimpleRecorder", "brand"))
        brand.addWidget(self.label("GRAVADOR DE ÁUDIO PARA WINDOWS", "muted"))
        title.addLayout(brand)
        title.addStretch()
        title.addWidget(self.label("WAV  ·  48 kHz  ·  16-bit", "muted"))
        root.addLayout(title)

        card1, content1 = self.card()
        content1.addWidget(self.label("01  /  FONTE DE ÁUDIO", "heading"))
        source_row = QHBoxLayout()
        self.source = QComboBox()
        self.source.setMinimumWidth(320)
        source_row.addWidget(self.source, 1)
        self.refresh_button = QPushButton("Atualizar")
        self.refresh_button.clicked.connect(self.refresh)
        source_row.addWidget(self.refresh_button)
        content1.addLayout(source_row)
        info = self.label("Sistema: áudio reproduzido na saída selecionada. Entrada: microfone ou interface.", "muted")
        info.setWordWrap(True)
        content1.addWidget(info)
        root.addWidget(card1)

        card2, content2 = self.card()
        content2.addWidget(self.label("02  /  DESTINO DAS GRAVAÇÕES", "heading"))
        pathrow = QHBoxLayout()
        initial = str(Path.home() / "Music")
        if not Path(initial).is_dir():
            initial = str(Path.home())
        self.folder = QLineEdit(str(self.settings.value("folder", initial)))
        self.folder.setMinimumWidth(260)
        self.folder.editingFinished.connect(self.persist_folder)
        pathrow.addWidget(self.folder, 1)
        browse = QPushButton("Escolher pasta")
        browse.clicked.connect(self.choose_folder)
        pathrow.addWidget(browse)
        content2.addLayout(pathrow)
        content2.addSpacing(16)
        content2.addWidget(self.label("NOME BASE DO ARQUIVO", "heading"))
        self.filename = QLineEdit("Gravacao")
        content2.addWidget(self.filename)
        content2.addWidget(self.label("Data e horário serão acrescentados automaticamente ao nome.", "muted"))
        root.addWidget(card2)
        card_quality, quality = self.card()
        quality.addWidget(self.label("03  /  QUALIDADE E VOLUME", "heading"))
        quality_row = QHBoxLayout()
        for title, attr, choices, default in (
            ("FREQUÊNCIA", "rate_combo", [("44,1 kHz",44100),("48 kHz",48000),("96 kHz",96000),("192 kHz",192000),("384 kHz",384000)], 1),
            ("PROFUNDIDADE", "bits_combo", [("16-bit PCM",16),("24-bit PCM",24),("32-bit float",32)], 1),
            ("GANHO DIGITAL", "gain_combo", [("Original",1.0),("+6 dB",2.0),("+12 dB",4.0),("+18 dB",8.0)], 1)
        ):
            column = QVBoxLayout()
            column.addWidget(self.label(title, "heading"))
            combo = QComboBox()
            for label, value in choices:
                combo.addItem(label, value)
            combo.setCurrentIndex(default)
            setattr(self, attr, combo)
            column.addWidget(combo)
            quality_row.addLayout(column, 1)
        quality.addLayout(quality_row)
        quality.addSpacing(16)
        hint = self.label("32-bit float preserva margem de processamento. Frequências acima das suportadas pelo dispositivo podem falhar ou ser reamostradas.", "muted")
        hint.setWordWrap(True)
        quality.addWidget(hint)
        root.addWidget(card_quality)

        card3, content3 = self.card()
        content3.addWidget(self.label("04  /  CONTROLE DA GRAVAÇÃO", "heading"))
        self.meter = LevelMeter()
        content3.addWidget(self.meter)
        self.audio_level = QLabel("Sem sinal de áudio")
        self.audio_level.setObjectName("muted")
        self.audio_level.setMinimumHeight(36)
        content3.addWidget(self.audio_level)
        state_row = QHBoxLayout()
        self.timer_label = self.label("00:00:00", "timer")
        state_row.addWidget(self.timer_label)
        state_row.addStretch()
        self.status = self.label("Pronto para gravar", "muted")
        state_row.addWidget(self.status)
        content3.addLayout(state_row)
        actions = QHBoxLayout()
        self.record_button = QPushButton("●  Gravar")
        self.record_button.setObjectName("record")
        self.record_button.clicked.connect(self.record)
        actions.addWidget(self.record_button, 2)
        self.pause_button = QPushButton("Pausar")
        self.pause_button.clicked.connect(self.toggle_pause)
        actions.addWidget(self.pause_button, 1)
        self.stop_button = QPushButton("Finalizar")
        self.stop_button.clicked.connect(self.stop)
        actions.addWidget(self.stop_button, 1)
        content3.addLayout(actions)
        root.addWidget(card3)
        root.addStretch()
        self.set_idle()

    def card(self):
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 19, 20, 19)
        layout.setSpacing(22)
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
        self.record_button.setEnabled(bool(self.devices))
        self.pause_button.setEnabled(False)
        self.stop_button.setEnabled(False)
        self.pause_button.setText("Pausar")
        self.source.setEnabled(bool(self.devices))
        self.refresh_button.setEnabled(True)
        self.folder.setEnabled(True)
        self.filename.setEnabled(True)
        for combo in (self.rate_combo, self.bits_combo, self.gain_combo):
            combo.setEnabled(True)

    def record(self):
        index = self.source.currentIndex()
        if index < 0 or index >= len(self.devices):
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
        device_id, loopback, _ = self.devices[index]
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.SeparateChannels)
        self.poller = QTimer(self)
        self.poller.timeout.connect(self.poll_status)
        self.poller.timeout.connect(self.poll_level)
        self.poller.start(150)
        self.process.readyReadStandardError.connect(self.read_error)
        self.process.finished.connect(self.process_finished)
        if getattr(sys, "frozen", False):
            executable = sys.executable
            arguments = ["--capture", device_id, "1" if loopback else "0", self.output_path, self.status_path, str(self.rate_combo.currentData()), str(self.bits_combo.currentData()), str(self.gain_combo.currentData())]
        else:
            executable = sys.executable
            arguments = [str(Path(__file__).resolve()), "--capture", device_id, "1" if loopback else "0", self.output_path, self.status_path]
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
