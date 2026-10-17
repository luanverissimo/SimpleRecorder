# SimpleRecorder

Gravador portátil de áudio para Windows 10/11 x64.

- Seleção de microfones, interfaces de entrada e áudio do sistema (WASAPI loopback).
- WAV PCM 16-bit estéreo a 48 kHz.
- Pausar, continuar e parar; interface em português.

## Executável

Abra **Actions → Build Windows EXE → execução mais recente → Artifacts → SimpleRecorder-Windows-x64** e extraia o arquivo ZIP. Ele contém `SimpleRecorder.exe`, sem necessidade de instalar Python.

O loopback captura o áudio misturado do dispositivo de saída escolhido, não um programa isolado. Drivers e conteúdo DRM podem limitar a captura.

## Compilação local

```powershell
pip install -r requirements.txt
pyinstaller --noconfirm --clean --onefile --windowed --name SimpleRecorder --collect-all soundcard main.py
```

A primeira versão ainda requer validação prática no Windows com diferentes drivers.
