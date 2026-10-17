import sys
import wave
import threading
from pathlib import Path
from datetime import datetime
import numpy as np
import soundcard as sc
from PySide6.QtCore import Qt, QObject, Signal, QTimer, QSettings
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QComboBox, QLabel, QFileDialog, QMessageBox, QFrame, QLineEdit, QProgressBar)

RATE = 48000
BLOCK = 2048

class Recorder(QObject):
    started = Signal()
    finished = Signal(str)
    failed = Signal(str)
    def __init__(self):
        super().__init__()
        self.stop_flag = threading.Event()
        self.pause_flag = threading.Event()
        self.thread = None

    def start(self, device, path):
        if self.thread and self.thread.is_alive():
            return
        self.stop_flag.clear()
        self.pause_flag.clear()
        self.thread = threading.Thread(target=self._capture, args=(device, path), daemon=True)
        self.thread.start()

    def _capture(self, device, path):
        try:
            with wave.open(str(path), "wb") as output:
                output.setnchannels(2)
                output.setsampwidth(2)
                output.setframerate(RATE)
                with device.recorder(samplerate=RATE, channels=2, blocksize=BLOCK) as source:
                    self.started.emit()
                    while not self.stop_flag.is_set():
                        frames = source.record(numframes=BLOCK)
                        if self.pause_flag.is_set():
                            continue
                        pcm = (np.clip(frames, -1.0, 1.0) * 32767).astype("<i2")
                        output.writeframes(pcm.tobytes())
            self.finished.emit(str(path))
        except Exception as exc:
            self.failed.emit(str(exc))

class SourceLoader(QObject):
    loaded = Signal(object)
    failed = Signal(str)
    def load(self):
        def task():
            try:
                sources = list(sc.all_microphones(include_loopback=True))
                self.loaded.emit(sources)
            except Exception as exc:
                self.failed.emit(str(exc))
        threading.Thread(target=task, daemon=True).start()

class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SimpleRecorder — Gravador de áudio")
        self.setMinimumSize(690, 530)
        self.resize(760, 580)
        self.settings = QSettings("SimpleRecorder", "SimpleRecorder")
        self.sources = []
        self.recorder = Recorder()
        self.recorder.started.connect(self.on_started)
        self.recorder.finished.connect(self.on_finished)
        self.recorder.failed.connect(self.on_failed)
        self.loader = SourceLoader()
        self.loader.loaded.connect(self.sources_loaded)
        self.loader.failed.connect(self.sources_failed)
        self.started_at = None
        self.pause_started = None
        self.pause_seconds = 0
        self.current_path = None
        self.build_ui()
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.update_clock)
        self.refresh_sources()

    def build_ui(self):
        self.setStyleSheet("""
            QWidget { background:#10131b; color:#e8edf8; font-family:'Segoe UI'; font-size:13px; }
            QFrame#panel { background:#1b2130; border:1px solid #303a50; border-radius:18px; }
            QLabel#brand { font-size:27px; font-weight:800; color:#ffffff; }
            QLabel#sub { color:#8e9cb5; font-size:12px; }
            QLabel#section { font-size:13px; font-weight:700; color:#dbe4f5; }
            QLabel#clock { font-size:49px; font-weight:700; color:#ffffff; }
            QLabel#status { color:#aab8d1; }
            QComboBox, QLineEdit { background:#121826; border:1px solid #3b4862;
                border-radius:10px; padding:11px 12px; min-height:22px; color:#f5f7fc; }
            QComboBox::drop-down { border:0; width:28px; }
            QComboBox QAbstractItemView { background:#202a3d; color:white; selection-background-color:#3e5a8a; }
            QPushButton { background:#303b51; color:#edf2ff; border:1px solid #45536b;
                border-radius:10px; padding:12px 18px; font-weight:600; }
            QPushButton:hover { background:#40516e; }
            QPushButton:disabled { background:#222a38; color:#68748a; border-color:#30394a; }
            QPushButton#record { background:#ee4766; border:0; color:white; font-size:15px; }
            QPushButton#record:hover { background:#ff607d; }
            QPushButton#stop { background:#334158; }
            QProgressBar { background:#111725; border:0; border-radius:4px; max-height:7px; }
            QProgressBar::chunk { background:#ed4d6b; border-radius:4px; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(27, 24, 27, 24)
        root.setSpacing(19)
        header = QHBoxLayout()
        brand = QVBoxLayout()
        logo = QLabel("●  SimpleRecorder")
        logo.setObjectName("brand")
        brand.addWidget(logo)
        sub = QLabel("GRAVAÇÃO DE ÁUDIO  /  WINDOWS")
        sub.setObjectName("sub")
        brand.addWidget(sub)
        header.addLayout(brand)
        header.addStretch()
        chip = QLabel("WAV  •  48 kHz  •  16-bit")
        chip.setStyleSheet("color:#92a9ce;background:#222e43;border-radius:10px;padding:10px;")
        header.addWidget(chip)
        root.addLayout(header)

        panel = QFrame()
        panel.setObjectName("panel")
        body = QVBoxLayout(panel)
        body.setContentsMargins(21, 21, 21, 21)
        body.setSpacing(12)
        body.addWidget(self.section("01   FONTE DE ÁUDIO"))
        row = QHBoxLayout()
        self.device_combo = QComboBox()
        self.device_combo.setSizePolicy(self.device_combo.sizePolicy().horizontalPolicy(), self.device_combo.sizePolicy().verticalPolicy())
        row.addWidget(self.device_combo, 1)
        self.refresh_btn = QPushButton("↻  Atualizar")
        self.refresh_btn.clicked.connect(self.refresh_sources)
        row.addWidget(self.refresh_btn)
        body.addLayout(row)
        hint = QLabel("Áudio do sistema = som reproduzido na saída selecionada. Entrada = microfone ou interface.")
        hint.setObjectName("sub")
        hint.setWordWrap(True)
        body.addWidget(hint)
        root.addWidget(panel)

        panel2 = QFrame()
        panel2.setObjectName("panel")
        save = QVBoxLayout(panel2)
        save.setContentsMargins(21, 21, 21, 21)
        save.setSpacing(12)
        save.addWidget(self.section("02   PASTA DE DESTINO"))
        folder_row = QHBoxLayout()
        default_folder = str(Path.home() / "Music")
        if not Path(default_folder).exists():
            default_folder = str(Path.home())
        self.folder = QLineEdit(str(self.settings.value("folder", default_folder)))
        self.folder.setPlaceholderText("Selecione uma pasta para salvar gravações")
        self.folder.editingFinished.connect(self.save_folder)
        folder_row.addWidget(self.folder, 1)
        browse = QPushButton("📁  Procurar")
        browse.clicked.connect(self.browse_folder)
        folder_row.addWidget(browse)
        save.addLayout(folder_row)
        save.addWidget(self.section("NOME DO ARQUIVO"))
        self.filename = QLineEdit("Gravacao")
        self.filename.setPlaceholderText("Nome do arquivo")
        save.addWidget(self.filename)
        hint2 = QLabel("O horário é acrescentado automaticamente para evitar sobrescrever gravações.")
        hint2.setObjectName("sub")
        save.addWidget(hint2)
        root.addWidget(panel2)

        bottom = QFrame()
        bottom.setObjectName("panel")
        control = QVBoxLayout(bottom)
        control.setContentsMargins(21, 15, 21, 21)
        time_row = QHBoxLayout()
        self.time_label = QLabel("00:00:00")
        self.time_label.setObjectName("clock")
        time_row.addWidget(self.time_label)
        time_row.addStretch()
        self.status = QLabel("●  Pronto para gravar")
        self.status.setObjectName("status")
        time_row.addWidget(self.status)
        control.addLayout(time_row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        control.addWidget(self.progress)
        buttons = QHBoxLayout()
        self.record_btn = QPushButton("●  Iniciar gravação")
        self.record_btn.setObjectName("record")
        self.record_btn.clicked.connect(self.record)
        buttons.addWidget(self.record_btn, 2)
        self.pause_btn = QPushButton("Ⅱ  Pausar")
        self.pause_btn.clicked.connect(self.pause)
        buttons.addWidget(self.pause_btn, 1)
        self.stop_btn = QPushButton("■  Finalizar")
        self.stop_btn.setObjectName("stop")
        self.stop_btn.clicked.connect(self.stop)
        buttons.addWidget(self.stop_btn, 1)
        control.addLayout(buttons)
        root.addWidget(bottom)
        root.addStretch()
        self.reset_buttons()

    def section(self, value):
        label = QLabel(value)
        label.setObjectName("section")
        return label

    def save_folder(self):
        self.settings.setValue("folder", self.folder.text().strip())

    def browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Selecionar pasta para gravações",
            self.folder.text() if Path(self.folder.text()).is_dir() else str(Path.home()))
        if folder:
            self.folder.setText(folder)
            self.save_folder()

    def refresh_sources(self):
        self.refresh_btn.setEnabled(False)
        self.device_combo.setEnabled(False)
        self.device_combo.clear()
        self.device_combo.addItem("Buscando dispositivos de áudio...")
        self.loader.load()

    def sources_loaded(self, sources):
        self.sources = sources
        self.device_combo.clear()
        for source in sources:
            kind = "🔊  Áudio do sistema" if source.isloopback else "🎙  Entrada de áudio"
            self.device_combo.addItem(f"{kind}  —  {source.name}")
        if not sources:
            self.device_combo.addItem("Nenhuma fonte encontrada")
        self.refresh_btn.setEnabled(True)
        self.device_combo.setEnabled(bool(sources))
        self.record_btn.setEnabled(bool(sources))

    def sources_failed(self, message):
        self.device_combo.clear()
        self.device_combo.addItem("Não foi possível consultar os dispositivos")
        self.refresh_btn.setEnabled(True)
        self.record_btn.setEnabled(False)
        self.status.setText("Erro ao consultar dispositivos")
        QMessageBox.warning(self, "Fontes de áudio", message)

    def record(self):
        index = self.device_combo.currentIndex()
        if index < 0 or index >= len(self.sources):
            QMessageBox.warning(self, "Fonte", "Selecione uma fonte de áudio.")
            return
        folder = Path(self.folder.text().strip()).expanduser()
        if not folder.is_dir():
            QMessageBox.warning(self, "Pasta inválida", "Selecione uma pasta existente para salvar o áudio.")
            return
        import re
        base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", self.filename.text().strip()).strip(" .")
        if not base:
            base = "Gravacao"
        path = folder / f"{base}_{datetime.now():%Y-%m-%d_%H-%M-%S}.wav"
        if path.exists():
            QMessageBox.warning(self, "Arquivo existente", "Já existe um arquivo com esse nome. Aguarde um segundo e tente novamente.")
            return
        self.save_folder()
        self.current_path = path
        self.record_btn.setEnabled(False)
        self.pause_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.device_combo.setEnabled(False)
        self.refresh_btn.setEnabled(False)
        self.status.setText("◌  Conectando à fonte...")
        self.recorder.start(self.sources[index], path)

    def on_started(self):
        self.started_at = datetime.now()
        self.pause_started = None
        self.pause_seconds = 0
        self.pause_btn.setEnabled(True)
        self.status.setText("●  Gravando")
        self.clock.start(250)

    def update_clock(self):
        if not self.started_at:
            return
        now = self.pause_started or datetime.now()
        seconds = max(0, int((now - self.started_at).total_seconds() - self.pause_seconds))
        self.time_label.setText(f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}")
        self.progress.setValue((seconds * 2) % 101)

    def pause(self):
        if self.pause_started:
            self.pause_seconds += (datetime.now() - self.pause_started).total_seconds()
            self.pause_started = None
            self.recorder.pause_flag.clear()
            self.pause_btn.setText("Ⅱ  Pausar")
            self.status.setText("●  Gravando")
        else:
            self.pause_started = datetime.now()
            self.recorder.pause_flag.set()
            self.pause_btn.setText("▶  Continuar")
            self.status.setText("Ⅱ  Pausado")
        self.update_clock()

    def stop(self):
        self.recorder.stop_flag.set()
        self.stop_btn.setEnabled(False)
        self.pause_btn.setEnabled(False)
        self.status.setText("◌  Finalizando arquivo...")

    def reset_buttons(self):
        self.clock.stop() if hasattr(self, "clock") else None
        self.record_btn.setEnabled(bool(self.sources))
        self.pause_btn.setEnabled(False)
        self.stop_btn.setEnabled(False)
        self.pause_btn.setText("Ⅱ  Pausar")
        self.device_combo.setEnabled(bool(self.sources))
        self.refresh_btn.setEnabled(True)
        self.started_at = None

    def on_finished(self, path):
        self.reset_buttons()
        self.progress.setValue(100)
        self.status.setText("✓  Arquivo salvo")
        QMessageBox.information(self, "Gravação salva", f"Áudio salvo com sucesso:\n{path}")

    def on_failed(self, message):
        self.reset_buttons()
        self.status.setText("✕  Erro na captura")
        QMessageBox.critical(self, "Falha na gravação", message)

    def closeEvent(self, event):
        if self.recorder.thread and self.recorder.thread.is_alive():
            self.recorder.stop_flag.set()
            self.recorder.thread.join(timeout=3)
            if self.recorder.thread.is_alive():
                event.ignore()
                QMessageBox.information(self, "Finalizando", "Aguarde o arquivo de áudio ser finalizado.")
                return
        self.save_folder()
        event.accept()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("SimpleRecorder")
    window = Window()
    window.show()
    sys.exit(app.exec())
