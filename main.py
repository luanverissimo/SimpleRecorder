import sys
import wave
import threading
from pathlib import Path
from datetime import datetime

import numpy as np
import soundcard as sc
from PySide6.QtCore import QObject, Signal, QTimer
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QComboBox, QLabel, QFileDialog, QMessageBox

RATE = 48000
FRAMES = 2048

class Recorder(QObject):
    finished = Signal(str)
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.thread = None

    def start(self, device, path):
        self.stop_event.clear()
        self.pause_event.clear()
        self.thread = threading.Thread(target=self.run, args=(device, path), daemon=True)
        self.thread.start()

    def run(self, device, path):
        try:
            with wave.open(path, "wb") as output:
                output.setnchannels(2)
                output.setsampwidth(2)
                output.setframerate(RATE)
                with device.recorder(samplerate=RATE, channels=2, blocksize=FRAMES) as source:
                    while not self.stop_event.is_set():
                        samples = source.record(numframes=FRAMES)
                        if self.pause_event.is_set():
                            continue
                        pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
                        output.writeframes(pcm.tobytes())
            self.finished.emit(path)
        except Exception as exc:
            self.failed.emit(str(exc))

class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SimpleRecorder")
        self.resize(490, 245)
        self.setStyleSheet("QWidget{background:#171923;color:#f3f4f6;font-size:13px} QComboBox,QPushButton{background:#292d3a;border:1px solid #42485b;border-radius:8px;padding:10px} QPushButton:hover{background:#394158} QPushButton:disabled{color:#777}")
        self.recorder = Recorder()
        self.recorder.finished.connect(self.done)
        self.recorder.failed.connect(self.error)
        self.devices = []
        self.started = None
        self.paused_at = None
        self.paused_total = 0
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        title = QLabel("● SimpleRecorder")
        title.setStyleSheet("font-size:21px;font-weight:bold;color:#82b7ff")
        layout.addWidget(title)
        layout.addWidget(QLabel("Fonte de áudio"))
        row = QHBoxLayout()
        self.sources = QComboBox()
        row.addWidget(self.sources, 1)
        refresh = QPushButton("Atualizar")
        refresh.clicked.connect(self.refresh)
        row.addWidget(refresh)
        layout.addLayout(row)
        self.status = QLabel("Pronto para gravar")
        layout.addWidget(self.status)
        controls = QHBoxLayout()
        self.record_btn = QPushButton("● Gravar")
        self.pause_btn = QPushButton("Pausar")
        self.stop_btn = QPushButton("■ Parar")
        self.record_btn.clicked.connect(self.record)
        self.pause_btn.clicked.connect(self.pause)
        self.stop_btn.clicked.connect(self.stop)
        for button in (self.record_btn, self.pause_btn, self.stop_btn):
            controls.addWidget(button)
        layout.addLayout(controls)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.reset()
        self.refresh()

    def refresh(self):
        self.sources.clear()
        self.devices.clear()
        try:
            for mic in sc.all_microphones(include_loopback=True):
                self.devices.append(mic)
                prefix = "Sistema · " if mic.isloopback else "Entrada · "
                self.sources.addItem(prefix + mic.name)
            if not self.devices:
                self.status.setText("Nenhuma fonte encontrada")
        except Exception as exc:
            self.status.setText("Falha ao listar fontes: " + str(exc))

    def record(self):
        index = self.sources.currentIndex()
        if index < 0:
            QMessageBox.warning(self, "Sem fonte", "Selecione uma fonte de áudio.")
            return
        folder = Path.home() / "Music"
        if not folder.is_dir():
            folder = Path.home()
        default = str(folder / ("SimpleRecorder_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".wav"))
        path, _ = QFileDialog.getSaveFileName(self, "Salvar gravação", default, "Áudio WAV (*.wav)")
        if not path:
            return
        if not path.lower().endswith(".wav"):
            path += ".wav"
        self.recorder.start(self.devices[index], path)
        self.started = datetime.now()
        self.paused_at = None
        self.paused_total = 0
        self.record_btn.setEnabled(False)
        self.pause_btn.setEnabled(True)
        self.stop_btn.setEnabled(True)
        self.sources.setEnabled(False)
        self.status.setText("Gravando... 00:00")
        self.timer.start(500)

    def tick(self):
        if self.started is None:
            return
        now = self.paused_at or datetime.now()
        seconds = max(0, int((now - self.started).total_seconds() - self.paused_total))
        state = "Pausado" if self.paused_at else "Gravando"
        self.status.setText(f"{state}... {seconds // 60:02}:{seconds % 60:02}")

    def pause(self):
        if self.paused_at:
            self.paused_total += (datetime.now() - self.paused_at).total_seconds()
            self.paused_at = None
            self.recorder.pause_event.clear()
            self.pause_btn.setText("Pausar")
        else:
            self.paused_at = datetime.now()
            self.recorder.pause_event.set()
            self.pause_btn.setText("Continuar")
        self.tick()

    def stop(self):
        self.recorder.stop_event.set()
        self.stop_btn.setEnabled(False)
        self.pause_btn.setEnabled(False)
        self.status.setText("Finalizando arquivo...")

    def reset(self):
        self.timer.stop()
        self.started = None
        self.record_btn.setEnabled(True)
        self.pause_btn.setEnabled(False)
        self.stop_btn.setEnabled(False)
        self.pause_btn.setText("Pausar")
        self.sources.setEnabled(True)

    def done(self, path):
        self.reset()
        self.status.setText("Salvo em: " + path)

    def error(self, message):
        self.reset()
        self.status.setText("Falha na gravação")
        QMessageBox.critical(self, "Erro de captura", message)

    def closeEvent(self, event):
        if self.recorder.thread and self.recorder.thread.is_alive():
            self.recorder.stop_event.set()
            self.recorder.thread.join(timeout=4)
            if self.recorder.thread.is_alive():
                event.ignore()
                QMessageBox.warning(self, "Aguarde", "A gravação ainda está sendo finalizada.")
                return
        event.accept()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = Window()
    window.show()
    sys.exit(app.exec())
