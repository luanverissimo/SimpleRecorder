# SimpleRecorder

Gravador de áudio portátil para Windows 10/11 x64.

## Recursos

- Interface escura redesenhada, com relógio de gravação e estados visíveis.
- Seleção de microfones, interfaces e áudio do sistema via WASAPI loopback.
- Pasta de destino escolhida pelo usuário e lembrada entre execuções.
- Nome base editável, com data e horário automáticos para evitar sobrescrita.
- Iniciar, pausar, continuar e finalizar gravações WAV estéreo PCM 16-bit a 48 kHz.
- Inicialização de fontes e captura em threads de trabalho para não bloquear a interface.

## Baixar o executável

Abra **Actions → Build Windows EXE → execução mais recente concluída com sucesso → Artifacts → SimpleRecorder-Windows-x64**. Extraia o ZIP e execute `SimpleRecorder.exe`.

O programa não precisa de instalação. A configuração da pasta de saída é mantida pelo Windows por meio de QSettings.

## Compilar localmente

```powershell
pip install -r requirements.txt
pyinstaller --noconfirm --clean --onefile --windowed --name SimpleRecorder --collect-all soundcard main.py
```

**Observações:** o loopback grava a mistura de áudio do dispositivo de saída selecionado, não o áudio isolado de um aplicativo. A captura pode ser afetada por drivers e conteúdo protegido. A compilação automatizada não substitui os testes reais de dispositivos em Windows.
