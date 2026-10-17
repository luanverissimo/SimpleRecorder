# SimpleRecorder — nova arquitetura (planejamento)

## Referência técnica

https://github.com/masonasons/AudioCapture

O projeto de referência usa WASAPI/Windows Audio Session API e, em Windows 10 2004+, AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK para capturar áudio por processo. Também documenta captura geral, entradas, formatos e mixagem.

**Licenciamento:** o repositório de referência não apresenta uma licença de código aberto permissiva explícita (README diz "as-is for educational and personal use"). Portanto, **não copiar arquivos-fonte** do projeto sem obter autorização/licença do autor. Usar apenas APIs públicas, ideias e arquitetura como referência para uma implementação própria.

## Substituição da versão anterior

- Abandonar PySide6/soundcard/PyInstaller como solução final.
- Implementar captura nativa WASAPI em C++ ou C# (.NET com APIs Windows), com suporte a captura por processo e por dispositivo.
- Executar descoberta e captura fora da thread de interface; cancelamento com timeout e mensagens de erro legíveis.
- Criar interface moderna com hierarquia clara, escalonamento DPI, controles acessíveis e layout responsivo.
- Fontes: aplicativos específicos, saída do sistema e microfones.
- Pasta de destino persistente, nome automático, pausa/continuação, temporizador e indicador de nível.
- Distribuição portátil x64 via GitHub Actions.
- Testes obrigatórios: iniciar/parar sem travar, capturar um processo, capturar áudio geral, gravar microfone, pausa, troca de dispositivo, desconexão de dispositivo, escalonamento 125%/150%, salvar em pasta sem permissão.

## Estado

Documento de migração. **Não representa uma implementação compilada ou validada.** O arquivo Python antigo permanece apenas até ser substituído por um aplicativo nativo funcional.
