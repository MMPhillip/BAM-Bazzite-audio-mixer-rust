# Arquitetura atual — BAM v0.9.38.10

## Camadas

1. **Pool persistente v0.9.33:** `pipewire-pulse.conf.d` expõe oito `module-null-sink` nomeados `bam_*`, independentemente do GTK e da API. Sua função é manter destinos estáveis para aplicativos e softwares externos, não encaminhar diretamente áudio ao headset.
2. **Controlador `backend/core.py`:** descobre sinks/sink-inputs do PipeWire dinamicamente, resolve a saída Monitor (automática/manual), gerencia conexões `module-loopback`, volumes, estado e canais; seu código não deve depender do nome de um programa nem do fabricante de um dispositivo.
3. **API local `backend/server.py`:** socket UNIX por usuário em `$XDG_RUNTIME_DIR/bam-mixer-v0938/control.sock`; aceita requisições JSON terminadas por `\n` e responde com `{"ok": ..., "data": ...}` ou erro. Não expõe serviço de rede.
4. **Interface `ui/`:** GTK4, comunicação por socket, leitores de medidor e captura, Drag & Drop e controles de Masters/entrada/saída.
5. **Startup opcional `startup/`:** desktop entry do GNOME só após login, aguarda 10 s, inicia serviço uma vez e abre a UI somente com API pronta. A configuração do pool é separada deste autostart.

## Fluxo de áudio

```text
Aplicativo/stream externo -> bam_* (pool permanente)
                                   |-- [loopback Monitor direto] -> saída física selecionada
                                   +-- [loopback Stream direto]  -> bam_stream_master_v1 -> OBS (monitor)
```

**Não usar** a antiga cascata com barramento Monitor intermediário. Sua substituição pelas pontes diretas foi validada pelo usuário após chiado nas trocas de canal.

## Requisitos de desenho

- Cartões são nomes livres; `bam_browser` é um ID técnico de compatibilidade, não uma regra para navegadores.
- Uma mesma aplicação pode ter fluxos em múltiplas saídas virtuais; configurações feitas em softwares externos devem ser respeitadas.
- O Monitor pode seguir a saída padrão do sistema ou uma escolha manual selecionada dentre as saídas PipeWire atuais. Identificadores temporariamente ausentes não podem derrubar a API.
- A ativação de pontes acompanha fluxos ativos; evitar pontes ociosas persistentes e varreduras apertadas.
- Evitar alteração de `default-sink`, reinício de PipeWire e serviços antigos a partir da UI.
- Nunca criar `Restart=always` ou timers de recuperação persistentes.
- Mover canal deve ser robusto para mudanças rápidas e preservar o volume de cada canal de áudio.

## Integração OBS

No OBS, selecione o monitor de `bam_stream_master_v1` como fonte de áudio Stream. A captura depende do módulo ativo e da seleção na interface; o Microfone é um fluxo independente selecionável.

## Estado persistente

O backend guarda perfis e preferências sob os diretórios de configuração do usuário e arquivos de runtime sob `$XDG_RUNTIME_DIR`. O autostart tem registros em `~/.local/state/bam-startup-v09389/startup.log`. Os módulos do pool são definidos no PipeWire, não criados pelo processo BAM.


## Plugins (iniciado na v0.9.38.24)

A arquitetura futura terá: catálogo de plugins Linux, configuração persistente de cadeias por canal, host DSP **separado da GTK** e adaptador de áudio com bypass e recuperação de falhas, evitando interferir na rota Monitor/Stream. A fundação atual está em `backend/plugins.py`, com API e CLI; executa somente leitura de diretórios e gravação de JSON, **sem carregar bibliotecas nativas nem módulos PipeWire**. Um único diretório de pesquisa escolhido pelo usuário, inclusive subpastas, sem varredura global. LV2/LADSPA são a primeira prioridade de execução; CLAP/VST3 Linux catalogados para integração posterior. Plugins Windows, Wine, Yabridge e Carla excluídos. Presets e cadeias são dados de configuração, não sinal de DSP ativo.


## v0.9.38.25 — host LADSPA offline separado

O módulo `backend/ladspa_host.py` executa a ABI LADSPA (descriptor, instantiate, connect_port, run, cleanup) apenas dentro de subprocesso, com limites para CPU/memória, renderizando arquivos WAV curtos. A API e a UI não importam nem carregam bibliotecas de plugins. Entrada e saída não se sobrepõem; falhas não substituem arquivos do usuário. A configuração de cadeia permanece em bypass e nenhuma porta PipeWire é alterada. Teste com módulo LADSPA real compilado em CI demonstra mudança das amostras; este host ainda não é engine de áudio em tempo real nem sandbox de segurança. Suporte estéreo, LV2, parâmetros e host persistente faltam implementar.


## v0.9.38.26 — estéreo nativo ou dual-mono

O subprocesso `ladspa_host.py` suporta 1 ou 2 canais PCM, usando os índices de porta LADSPA da biblioteca. Plugins 2x2 operam em uma única instância com as duas entradas/saídas conectadas; plugins 1x1 operam em instâncias independentes para esquerda e direita, evitando crossfeed inadvertido. Os parâmetros de entrada são passados como valores numéricos por porta após validação, mas ainda não interpretam as pistas de escala do descritor. Continua offline sem acesso aos módulos PipeWire nem alteração dos perfis BAM.
