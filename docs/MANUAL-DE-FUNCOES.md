# Manual de funções do BAM

[Início](../README.md) · [Instalação](INSTALACAO.md) · [Diagnóstico](DIAGNOSTICO.md)

## Operação do pacote 0.9.39

### Cartões e Roteamento

Em **Cartões**, cada canal tem dois controles verticais. Em **Roteamento**, leia o nome e os ícones à esquerda e siga a linha até **Monitor** ou **Stream · OBS**. Ambos os modos usam os mesmos volumes, medidores, cores, associações e vínculos. Trocar de aba preserva o sinal. A última aba escolhida é salva.

| Ação | Resultado |
| --- | --- |
| Clicar em **+** junto ao nome | Abre a busca de aplicativos daquele canal |
| Clicar em **+** numa célula da tabela | Ativa a rota correspondente |
| Clicar no fone | Zera a escuta local e permite recuperar o último volume positivo |
| Desligar o envio Stream | Interrompe o envio ao OBS e conserva o valor do fader |
| Acionar a corrente | Vincula os faders proporcionalmente, inclusive ao voltar de zero |
| Arrastar um ícone | Transfere a associação para outro canal visível |
| Arrastar uma área livre | Reordena o canal sem mudar o destino de áudio |

**Exemplo de uso.** Para ouvir o navegador sem transmiti-lo, mantenha o Monitor ativo na linha do navegador e desligue o envio Stream. Na linha Música, desligue a corrente antes de ajustar Monitor para 70% e Stream para 40%. Os volumes mestres continuam sendo aplicados a cada mistura.

### Organizar canais e aplicativos

1. Use **+ Canal** se houver menos de nove canais. Um canal recém-criado começa inativo. Ative-o pelo menu do canal.
2. Clique no **+** próximo ao nome e procure o aplicativo pelo nome ou identificador. A lista mostra também programas abertos ou salvos. Use **Associar** ou **Mover** conforme a origem.
3. Cada canal aceita oito aplicativos. Para liberar uma vaga, remova uma associação pelo menu. O aplicativo continua instalado.
4. O menu também permite renomear, mudar a cor, trocar ícones, editar a posição e escolher a saída virtual. Se ela já estiver ocupada, os cartões trocam de destino. Remova as associações antes de excluir o canal.

A faixa horizontal de aplicativos foi substituída pelo seletor pesquisável. Quando o espaço diminui, as setas permitem percorrer páginas. Para reordenar entre páginas, use **Posição → Mover canal**. Para transferir um aplicativo distante, abra o seletor no canal de destino. A paginação não interrompe canais ocultos.

### Aparência

Use **Aparência** para escolher Estúdio, Clássico, Compacto, Palco, Violeta ou Claro. Personalize fundo, cartões, destaque e tamanho. Salve com um nome novo para preservar o perfil anterior. As cores individuais acompanham o canal entre abas. No menu do canal, **Usar cor do perfil** desfaz a personalização individual.

### Monitor, OBS e microfones

- **Monitor Mix** seleciona o dispositivo de escuta do BAM. A opção automática acompanha a saída padrão do sistema.
- **Stream Mix** ajusta a mistura enviada ao OBS. Use o botão de cópia para obter `bam_stream_master_v1.monitor`. Evite capturar o mesmo aplicativo duas vezes.
- **Mic principal** seleciona a entrada padrão do sistema. Aplicativos abertos podem manter a seleção anterior.
- **Entradas** abre cartões para fontes físicas compatíveis identificadas por `alsa_input` ou `bluez_input`. Cada fader ajusta o ganho de captura de 0 a 100% para os programas que usam aquela fonte. O painel não muda o microfone padrão nem encaminha o som para os fones ou OBS. Feche e reabra o painel após conectar uma nova entrada.

Os medidores adicionais leem o sinal em memória enquanto o painel está aberto. O medidor principal permanece separado. Os medidores dos canais estimam o nível após o fader a partir do pico capturado e do ganho aplicado.

### Referência técnica das mudanças recentes

| Função no pacote | Finalidade |
| --- | --- |
| `Controller._warm_slots` | Identifica canais associados que precisam de pontes prontas |
| `Controller._quiet_start` e `_move_playback` | Protegem o início e a transferência do fluxo |
| `Controller._transfer_monitor` e `_confirm_monitor` | Movem apenas o Monitor e confirmam o destino do conjunto |
| `vlc_direct.ready_sink` | Verifica associação, serviço e pontes antes de solicitar o destino |
| `MixerWindow.switch_view` e `ChannelStrip.set_view` | Reutilizam controles ao mudar de aba |
| `layout.pages` e `MixerWindow.place_cards` | Calculam as páginas e posicionam os controles |
| `capture_cards` e `set_capture_gain` | Enumeram fontes físicas e ajustam a entrada identificada pelo nome |

## Plugins na árvore integrada

O controlador mantém as operações `plugins_status`, `plugins_folder`, `plugins_add`, `plugins_remove`, `plugins_bypass`, `plugins_save_preset` e `plugins_load_preset`. Para consultar o catálogo, use `python3 tools/bam-plugins.py status` na raiz da cópia do GitHub. O host LADSPA trata arquivos offline e não altera Monitor ou Stream.

## Referência do código anterior

As seções seguintes preservam a referência técnica iniciada na 0.9.38.10 e ampliada até a 0.9.38.26. Os caminhos, scripts, callbacks e comandos dessas revisões podem diferir do ZIP 0.9.39. Para instalar o pacote, siga o [guia de instalação](INSTALACAO.md).

### Convenções e contratos

- **Monitor:** reprodução dos canais virtuais em saída física selecionada manualmente ou pelo default PipeWire.
- **Stream:** sinal independente direcionado ao master `bam_stream_master_v1`, capturável no OBS.
- **Canal/cartão:** nome visual livre; ID de destino técnico `bam_*` é independente dos aplicativos.
- **API:** socket UNIX por usuário, JSON por linha; não é uma API pública de rede.
- **Segurança:** não usar `sudo` para interface/backend, não descarregar módulos não pertencentes ao BAM e não reativar serviços antigos.
- As assinaturas abaixo foram extraídas da árvore sintática Python do snapshot; as descrições apontam o **papel** da função, não uma garantia de execução bem-sucedida em todo hardware.

### Principais operações da API

| `op` | Efeito |
|---|---|
| `ping`, `status`, `performance`, `discover` | Prontidão, estado, desempenho e inventário dinâmico |
| `monitor_output` | Alterar a saída Monitor efetiva/preferida |
| `master_status`, `master_volume` | Consultar e ajustar Master Monitor/Stream |
| `configure` | Configurar volumes e habilitação de Monitor/Stream para cartão |
| `assign_app`, `unassign_app` | Associar ou desassociar aplicativos/fluxos sem regras fixas por app |
| `group_join`, `group_leave` | Membros de associação/grupo |
| `add`, `create_output`, `remove`, `reassign` | Gerenciar cartões/saídas/atribuições |

### Fluxos principais

#### Início da sessão gráfica

1. O GNOME carrega o XDG autostart depois do login.
2. `startup.startup.graphical_session()` confirma sessão do usuário; espera-se 10 s no modo `--after-login`.
3. `startup.startup.ensure_api()` consulta `api_ready()` e inicia serviço UMA vez se necessário.
4. A UI é aberta somente após resposta válida, sem restaurar os serviços Rust antigos.

#### Roteamento e transferência

1. `backend.server.watch_audio()` recebe eventos `pactl subscribe`.
2. `backend.server.reconcile()` solicita reconciliação de aplicativos ativos.
3. `backend.core.Controller.route_apps()` preserva escolhas externas de fluxo e gerencia as atribuições do BAM.
4. `Controller.reconcile_bridges()` mantém as pontes diretas Monitor e Stream apenas quando necessárias.
5. `Controller.reap_idle_bridges()` libera pontes ociosas, não as oito saídas de pool.

#### Mudança da saída física

1. `eligible_outputs()` inventaria sinks reais dinamicamente.
2. `resolve_monitor_output()` resolve preferência manual/automática e fallback não permanente.
3. A seleção na UI ou `tools/saida-bam.py` solicita a mudança via API.
4. O controlador atualiza/repara pontes Monitor sem precisar mudar o default do GNOME.

### Referência de funções por módulo

#### `backend/core.py` — Motor PipeWire e roteamento

Inventário de saídas e fluxos, verificação de módulos de pontes, preferências persistidas, manutenção do pool, roteamento por fluxo e controle de volumes.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `pactl(*args, timeout)` | Executa uma operação pactl com timeout e converte falhas do PipeWire em exceções AudioError. |
| `json_list(kind)` | Obtém lista JSON de objetos do PipeWire (sinks, fontes ou fluxos) e valida seu formato. |
| `sink_names()` | Constrói mapa de nome técnico de sink para índice atual do PipeWire. |
| `eligible_outputs()` | Enumerate live PipeWire outputs; never require a device vendor or bus. |
| `output_inventory()` | Live descriptive list of selectable destinations (vendor and bus agnostic). |
| `resolve_monitor_output(preference, available, system_default)` | Never resolve a saved sink name unless it still exists. |
| `physical()` | Compatibilidade com chamadas legadas; devolve as saídas Monitor elegíveis descobertas em tempo real. |
| `ensure_pool()` | Valida invariantes e disponibilidade de recursos antes de prosseguir. |
| `unit_state(unit)` | Consulta estado atual da unidade systemd de usuário sem habilitá-la. |
| `inactive_legacy()` | Detecta unidades e timers de versões BAM antigas ainda ativos antes de criar pontes. |
| `module_table()` | Obtém tabela de módulos PipeWire e argumentos para conferir propriedade antes de descarregar. |
| `parse_args(raw)` | Interpreta/normaliza dados recebidos do PipeWire, API ou preferências. |
| `expected(kind, name, sink)` | Monta especificação esperada de null-sink ou loopback para verificar os módulos de propriedade do BAM. |
| `matches(mod, spec)` | Compara módulo observado com a especificação esperada, evitando operar em módulos de terceiros. |
| `state_path()` | Determina local de arquivos de estado do usuário. |
| `safe_read(path, default)` | Lê JSON persistido de modo protegido, recusando links simbólicos e retornando padrão se ausente. |
| `atomic(path, data)` | Persiste um objeto JSON por substituição atômica, preservando permissões privadas. |
| `config()` | Lê ou prepara preferências persistidas. |
| `current_config()` | Obtém perfis de canais atuais, incluindo associações e slots persistidos. |
| `app_key(stream)` | Deriva identificador genérico de aplicativo a partir de propriedades do fluxo, ignorando loopbacks internos. |
| `module_specs(output)` | Monta matriz de pontes diretas Monitor/Stream necessárias a cada slot e à saída efetiva. |
| `owned_modules()` | Carrega e confere a relação de módulos criados por esta instância; evita usar IDs reaproveitados. |
| `module_owner_streams()` | Mapeia os sink-inputs associados a pontes cuja propriedade foi verificada. |
| `verified_bridge_stream(mid, spec, label, timeout)` | Wait briefly for PipeWire to publish a *verified* loopback sink-input. |
| `Controller.__init__(self)` | Prepara estado interno do controlador, widgets ou serviço sem assumir dispositivos/aplicativos particulares. |
| `Controller._save_owned(self)` | Persiste o estado de forma controlada, evitando alteração parcial de arquivos. |
| `Controller._refresh_sinks(self)` | Atualiza o estado exibido usando dados recentes, minimizando alterações redundantes. |
| `Controller.start(self)` | Inicializa controladores, recursos e o estado necessário ao processamento. |
| `Controller._load_owned(self, key)` | Create exactly one verified, manifest-owned module; undo if verification fails. |
| `Controller._unload_owned(self, key)` | Remove recursos selecionados, conferindo propriedade/validade antes de modificar o estado. |
| `Controller._ensure_pair(self, slot, profiles)` | Valida invariantes e disponibilidade de recursos antes de prosseguir. |
| `Controller._live_slots(self, streams, sinks, profiles)` | Any live external playback in an enabled BAM channel. |
| `Controller.reconcile_bridges(self, now, streams, sinks)` | Event-driven bridge provisioning, with a small idle grace period. |
| `Controller.own_bridge_input(self, index)` | Determina se um sink-input pertence a uma ponte criada pelo controlador; usado para ignorar mudanças de volume internas. |
| `Controller.reap_idle_bridges(self)` | Called by event thread only when an idle grace deadline is pending. |
| `Controller._set_slot_gains(self, slot, profiles, masters)` | Software masters apply to bridge playback, never to app input volume. |
| `Controller.active_bridge(self, key)` | Retorna estado de uma ponte própria ativa e verificada. |
| `Controller.set_gain(self, key, value)` | Aplica uma seleção ou preferência do usuário, validando destino e estado existente. |
| `Controller.sync_all_gains(self)` | Atualiza o estado exibido usando dados recentes, minimizando alterações redundantes. |
| `Controller.set_master(self, bus, volume)` | Aplica uma seleção ou preferência do usuário, validando destino e estado existente. |
| `Controller.repair_monitor_bridges(self)` | Explicit, one-shot Monitor repair; never a background restart loop. |
| `Controller.set_monitor_output(self, name, persist)` | Swap direct Monitor bridges, then commit selected output atomically. |
| `Controller.refresh_monitor_target(self)` | Check live output/default changes only on PipeWire device events. |
| `Controller._channel_volumes(stream)` | Read exact PulseAudio per-channel volumes without inventing a 100% level. |
| `Controller._ramp_volume(idx, values, factor)` | Scale every channel equally; keep stereo balance and exact final gain. |
| `Controller._move_playback(self, stream, destination)` | Make the graph switch at silence, with a bounded input-volume ramp. |
| `Controller.route_apps(self, force_members)` | Default app routes apply to new streams, not manually moved streams. |
| `Controller.snapshot(self)` | Produz instantâneo de estado para UI, CLI ou diagnóstico, sem alterar a topologia. |
| `Controller.discover(self)` | Executa a descoberta dinâmica de aplicativos e saídas, gerando dados para o seletor. |
| `Controller.master_status(self)` | Expõe volumes Master e a saída Monitor selecionada/disponível para a interface. |
| `Controller.configure(self, req)` | Valida e aplica configuração de cartão (nome, habilitação, volumes Monitor e Stream). |
| `Controller.assign(self, req)` | Associa aplicativo ao cartão de destino, transfere fluxos e desfaz associação em caso de erro. |
| `Controller.set_channel_output(self, req)` | Bind a card to any of the eight persistent virtual sinks. |
| `Controller.unassign(self, req)` | Remove a associação e devolve os fluxos aplicáveis à saída física disponível. |
| `Controller.dispatch(self, req)` | Valida/roteia uma operação recebida para a função de controle apropriada. |
| `Controller.shutdown(self)` | Encerra recursos controlados e evita deixar fluxos sem saída quando possível. |

#### `backend/manager.py` — Modelo de canais e configurações

Regras de cartões, associação de aplicativos e fluxos, nomes livres, persistência e reordenação.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `is_pool_sink(name)` | Verifica se o nome recebido pertence aos oito destinos virtuais permanentes do BAM. |
| `preferred_slot(key, profile)` | Não impõe slot por tipo de aplicativo; deixa a migração usar slots explícitos ou ordem determinística. |
| `assign_pool_slots(channels)` | Assign missing slots deterministically; never change a saved assignment. |
| `ensure_pool_slots()` | One-time, atomic, restart-persistent migration preserving all cards/apps. |
| `command(*argv)` | Executa programa externo, retornando saída ou sinalizando falha de subprocesso. |
| `atomic_json(path, value)` | Persiste o estado de forma controlada, evitando alteração parcial de arquivos. |
| `config_lock()` | Serialize CLI profile writes across processes; reads remain atomic. |
| `load_config()` | Lê canais persistidos e valida esquema/estrutura antes do uso. |
| `normalize_key(s)` | Interpreta/normaliza dados recebidos do PipeWire, API ou preferências. |
| `get_app_key(stream)` | Consulta ou organiza dados atuais, sem assumir identificadores fixos de dispositivos/aplicativos. |
| `observe(streams)` | Agrupa fluxos PipeWire observados por identidade de aplicativo para exibição e roteamento. |
| `scan()` | Atualiza catálogo de fluxos de reprodução ativos usando JSON do pactl. |
| `channel_apps(primary, profile)` | Resolved real applications sharing ONE existing channel/transport. |
| `member_owners(config)` | Exact one-to-one app ownership; fail closed on overlapping channels. |
| `create_output(name)` | Independent virtual output. Identity does NOT come from an app. |
| `assign_app(channel, application)` | Atomically move any application between independent outputs. |
| `unassign_app(channel, application)` | Detach any member, even an original legacy anchor and even if active. |
| `group_join(primary, application)` | Backward-compatible API alias; new UI uses assign_app. |
| `group_leave(primary, application, seen)` | Backward-compatible API alias; no privileged first application. |
| `load_known()` | Lê histórico de aplicativos observados previamente para preencher o seletor sem abrir programas. |
| `remember_apps(items)` | Persistent app choices survive closing all their streams and processes. |
| `desktop_commands()` | Desktop-entry executable identities for open-app discovery on GNOME. |
| `running_apps()` | Best-effort current-user GUI applications (even with no audio). |
| `discover_catalog()` | Actual active audio + open recognized apps + persisted offline choices. |
| `put_channel(key, name, stream_enabled, monitor_volume, stream_volume, enabled)` | Cria ou atualiza perfil de cartão sob validação; preserva nome, faders e associação independente. |
| `remove_channel(key)` | Remove recursos selecionados, conferindo propriedade/validade antes de modificar o estado. |
| `print_channels()` | Imprime no terminal os perfis de canais cadastrados e seu estado. |
| `stop_handler(signum, frame)` | Recebe sinal de encerramento e solicita fim seguro do monitoramento. |
| `watch(interval)` | Observa alterações de aplicativos/áudio em intervalos controlados conforme a rotina de CLI. |
| `main()` | Interpreta argumentos de linha de comando e executa a ação solicitada. |

#### `backend/server.py` — Servidor de API local

Socket UNIX JSON, validação de requisições, assinante de eventos e reconciliação sem polling agressivo.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `Handler.handle(self)` | Recebe e responde a uma solicitação local de conexão/controle. |
| `watch_audio()` | No continual scan: one event wakes a debounced reconciliation. |
| `reconcile()` | Processa eventos de mudança de fluxos e descarregamento de pontes. |
| `main()` | Interpreta argumentos de linha de comando e executa a ação solicitada. |
| `main.stop(*_)` | Encerra monitoramento ou operação de áudio. |

#### `instalar.py` — Instalador consolidado da linha atual

Pré-checagem, instalação de backend/UI/serviço usuário, confirmação da API e rollback.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `command(*args, allow_fail)` | Executa programa externo, retornando saída ou sinalizando falha de subprocesso. |
| `check()` | Verifica pré-condições sem realizar alterações persistentes. |
| `service_text()` | Gera arquivo de serviço systemd com execução única e sem reinício automático. |
| `desktop_text()` | Gera atalho desktop para iniciar a interface ou o pós-login conforme o módulo. |
| `shell_text()` | Gera conteúdo do lançador que abre a UI ou chama o script de startup. |
| `atomic_text(path, content, mode)` | Persiste o estado de forma controlada, evitando alteração parcial de arquivos. |
| `wait_service_ready(timeout)` | Confirm that the new API socket actually answers; starting systemd is not enough. |
| `apply()` | Aplica uma alteração de configuração/instalação sob validação. |
| `rollback()` | Desfaz os arquivos e unidades criados pelo instalador correspondente. |
| `main()` | Interpreta argumentos de linha de comando e executa a ação solicitada. |

#### `pool/instalar-pool.py` — Instalação do pool permanente

Criação e reversão da configuração de oito sinks pelo PipeWire, independente do mixer.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `config_dir()` | Determina o caminho de configuração do PipeWire no espaço do usuário. |
| `generated_config()` | Produz o trecho de configuração permanente com oito null-sinks virtuais. |
| `run(*cmd, timeout)` | Executa operação definida com tratamento de erros e limites de tempo. |
| `sinks()` | Consulta destinos de reprodução atuais para checagem de pré-requisitos. |
| `active_bam_units()` | Busca serviços BAM antigos habilitados/ativos que poderiam conflitar com o novo pool. |
| `conflicting_configs(target)` | Identifica configurações PipeWire anteriores potencialmente incompatíveis com o pool permanente. |
| `check(target)` | Verifica pré-condições sem realizar alterações persistentes. |
| `apply(target)` | Aplica uma alteração de configuração/instalação sob validação. |
| `rollback(target)` | Desfaz os arquivos e unidades criados pelo instalador correspondente. |
| `verify(target)` | Confere condições e propriedade de arquivo para aplicar instalação/reversão com segurança. |
| `main()` | Interpreta argumentos de linha de comando e executa a ação solicitada. |

#### `startup/instalar.py` — Instalador de autostart

Criar/desfazer atalho XDG, preservar backup e garantir que serviço BAM não inicie no boot.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `digest(content)` | Calcula SHA-256 do conteúdo usado para conferir integridade de arquivo. |
| `read_file(path)` | Consulta ou organiza dados atuais, sem assumir identificadores fixos de dispositivos/aplicativos. |
| `launcher_text()` | Produz lançador para a sessão GNOME e/ou abertura manual da UI. |
| `desktop_text()` | Gera atalho desktop para iniciar a interface ou o pós-login conforme o módulo. |
| `atomic_write(path, content, mode)` | Persiste o estado de forma controlada, evitando alteração parcial de arquivos. |
| `systemd(*args)` | Executa subcomandos do systemd de usuário com timeout e captura de erros. |
| `unit_state()` | Consulta estado atual da unidade systemd de usuário sem habilitá-la. |
| `systemd_other_enabled()` | Procura outros serviços BAM habilitados para impedir inicialização concorrente. |
| `check()` | Verifica pré-condições sem realizar alterações persistentes. |
| `apply()` | Aplica uma alteração de configuração/instalação sob validação. |
| `restore()` | Restaura arquivos de backup quando os arquivos instalados ainda são reconhecidos. |
| `status()` | Retorna estado atual, útil para diagnóstico ou interface. |
| `main()` | Interpreta argumentos de linha de comando e executa a ação solicitada. |

#### `startup/startup.py` — Inicialização pós-login

Aguardar dez segundos após a sessão GNOME, bloquear instâncias duplicadas e iniciar API uma vez.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `runtime_dir()` | Resolve diretório de runtime do usuário, preferindo XDG_RUNTIME_DIR. |
| `graphical_session(env)` | Confirma que há sessão gráfica do usuário antes de executar o autostart. |
| `api_ready(socket_path)` | Confirma resposta válida do socket da API antes de abrir a UI. |
| `run_command(*cmd, timeout)` | Executa comando externo com timeout, sem fazer retries automáticos ilimitados. |
| `ensure_api()` | Inicia o serviço somente quando necessário, limitado a uma tentativa. |
| `log(message)` | Acrescenta informação de inicialização/erro ao log do autostart na área de estado do usuário. |
| `report_error(message)` | Registra e apresenta falha de inicialização sem abrir interface desconectada. |
| `take_ui_lock()` | Obtém bloqueio de execução para impedir duas janelas do mixer após login. |
| `main(argv)` | Interpreta argumentos de linha de comando e executa a ação solicitada. |

#### `tools/diagnosticar-obs.py` — Diagnóstico Stream/OBS

Inspecionar disponibilidade do master Stream e a fonte de captura para OBS.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `read_list(kind)` | Consulta ou organiza dados atuais, sem assumir identificadores fixos de dispositivos/aplicativos. |
| `check(sinks, sources, inputs, outputs)` | Verifica pré-condições sem realizar alterações persistentes. |
| `main()` | Interpreta argumentos de linha de comando e executa a ação solicitada. |

#### `tools/diagnosticar-rota.py` — Diagnóstico da rota

Inspecionar fontes, sinks e pontes sem alterar PipeWire.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `cmd(*args)` | Executa comando CLI e captura resultado para relatório somente leitura. |
| `main()` | Interpreta argumentos de linha de comando e executa a ação solicitada. |

#### `tools/diagnosticar.py` — Tools/diagnosticar.py

Funções auxiliares desta unidade do projeto; usar em conjunto com os módulos indicados no código.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `call(*args)` | Consulta mecanismo de áudio ou API local em um utilitário de diagnóstico. |

#### `tools/medir-desempenho.py` — Medição de desempenho

Amostras de CPU/memória de processos do mixer e do sistema; coleta somente leitura.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `sample()` | Obtém uma amostra de processos ou recursos para comparação temporal. |
| `perf_socket()` | Consulta desempenho reportado pelo socket da API local quando disponível. |
| `main()` | Interpreta argumentos de linha de comando e executa a ação solicitada. |

#### `tools/saida-bam.py` — CLI de saída física

Listar destinos atuais, ativar modo automático/manual e consultar o estado salvo.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `sinks()` | Consulta destinos de reprodução atuais para checagem de pré-requisitos. |
| `api(op, **args)` | Envia operação para socket BAM com parâmetros validados, usada na CLI de saída. |
| `main()` | Interpreta argumentos de linha de comando e executa a ação solicitada. |

#### `ui/app_events.py` — Eventos de aplicativos

Modelagem de eventos de descoberta e mudança de aplicativos/fluxos.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `is_audio_application_event(line)` | Only playback stream creation/destruction, never client/change noise. |
| `is_gui_app_unit(unit)` | GNOME application/transient scopes, not unrelated system units. |
| `AppEventWatcher.__init__(self, on_change, glib, gio, connection, which)` | Prepara estado interno do controlador, widgets ou serviço sem assumir dispositivos/aplicativos particulares. |
| `AppEventWatcher._deliver(self)` | Entrega atualização de evento ao consumidor da UI no contexto correto do GLib. |
| `AppEventWatcher._notify(self)` | Notifica observadores de que a lista de aplicativos pode ter mudado. |
| `AppEventWatcher._unit_event(self, _conn, _sender, _path, _interface, _signal, parameters)` | Reage a sinal recebido da sessão para agendar refresh de aplicativos. |
| `AppEventWatcher.start(self)` | Inicializa controladores, recursos e o estado necessário ao processamento. |
| `AppEventWatcher._read_pulse(self)` | Consulta ou organiza dados atuais, sem assumir identificadores fixos de dispositivos/aplicativos. |
| `AppEventWatcher.close(self)` | Encerra assinaturas/eventos/captura e libera recursos associados ao objeto. |

#### `ui/app_picker_model.py` — Seletor de aplicativos

Lista, filtro e estado de aplicativos detectados para associação.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `normalized_query(text)` | Normaliza consulta digitada para filtrar opções do seletor de aplicativos. |
| `candidate_rows(discovered, channels, destination, query)` | Return display-ready (app, label, activity, former_channel) entries. |

#### `ui/bam_source_discovery.py` — Descoberta de fontes PipeWire

Funções de leitura **somente pactl/PipeWire**, sem execução do antigo `bamctl` ou daemons históricos. São consumidas por `ui/bam_meters.py`.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `run_readonly(args, timeout)` | Consulta comandos de inventário com timeout, sem alterar rotas ou volumes. |
| `sources_for_outputs(names, sinks, sources)` | Confere o vínculo exato entre sink e monitor de áudio, recusando fontes de outro dispositivo. |

#### `ui/bam_meters.py` — Medidores Monitor/Stream

Leitura de sinais e atualização da interface, incluindo `bam_stream_master_v1.monitor`.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `recorder_command(binary, source)` | Fixed argv, never shell; the source name is a single argument. |
| `peak_s16le(buffer)` | Linear peak of signed little-endian 16-bit PCM, normalized 0..1. |
| `dbfs(peak)` | Numerical peak in dBFS; None for silence or no current signal. |
| `meter_fraction(peak)` | Visual 60 dB range, NOT a linear percent volume control. |
| `discover_sources()` | Read-only discovery of the actual OBS Stream monitor. |
| `channel_sink_name(app, sink_name)` | Valida exclusivamente saídas virtuais pertencentes ao pool fixo. |
| `discover_channel_sources(targets)` | Resolve verified live per-app input sources from the Control API's |
| `discover_persistent_channel_sources(sinks_by_channel)` | Resolve the real .monitor source for each persistent BAM channel. |
| `_Capture.__init__(self, source, binary)` | Prepara estado interno do controlador, widgets ou serviço sem assumir dispositivos/aplicativos particulares. |
| `_Capture.start(self)` | Inicializa controladores, recursos e o estado necessário ao processamento. |
| `_Capture.publish(self, data, at)` | Publish a *real* PCM peak; never invent a level from routing/status. |
| `_Capture.run(self)` | Executa operação definida com tratamento de erros e limites de tempo. |
| `_Capture.diagnostics(self)` | Atomic timing/counter snapshot, no audio samples leave this reader. |
| `_Capture._stop_process(proc)` | Finaliza de forma limitada o subprocesso de leitura de áudio após captura. |
| `_Capture.stop(self)` | Encerra monitoramento ou operação de áudio. |
| `_Capture.snapshot(self)` | Produz instantâneo de estado para UI, CLI ou diagnóstico, sem alterar a topologia. |
| `MeterService.__init__(self, discover, which, channel_discover, persistent_discover)` | Prepara estado interno do controlador, widgets ou serviço sem assumir dispositivos/aplicativos particulares. |
| `MeterService.start(self)` | Inicializa controladores, recursos e o estado necessário ao processamento. |
| `MeterService.set_channel_targets(self, targets)` | Update only the currently visible, healthy application channels. |
| `MeterService.set_channel_sinks(self, mapping)` | Bind meters to channels' actual persistent sink names, not app state. |
| `MeterService._persistent_channel_loop(self)` | A captura dos canais é independente da descoberta do Stream Master. |
| `MeterService._loop(self)` | Executa ciclo de leitura/atualização contínua com possibilidade de encerramento. |
| `MeterService._reconcile_captures(self, mapping, targets, scope)` | Publish capture changes before process teardown; bounded retry. |
| `MeterService.snapshot(self)` | Produz instantâneo de estado para UI, CLI ou diagnóstico, sem alterar a topologia. |
| `MeterService.channel_snapshot(self)` | Read-only peaks; GTK never waits for a capture process to stop. |
| `MeterService.capture_diagnostics(self)` | Report recorder freshness only; never include raw captured audio. |
| `MeterService.close(self)` | Encerra assinaturas/eventos/captura e libera recursos associados ao objeto. |

#### `ui/bam_microphone_meter.py` — Medidor de microfone

Captura de níveis do microfone selecionado independentemente dos cartões.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `MicrophoneMeter.__init__(self, which, factory)` | Prepara estado interno do controlador, widgets ou serviço sem assumir dispositivos/aplicativos particulares. |
| `MicrophoneMeter.start(self)` | Inicializa controladores, recursos e o estado necessário ao processamento. |
| `MicrophoneMeter.select(self, source)` | Troca fonte de captura do medidor ou dispositivo selecionado. |
| `MicrophoneMeter.snapshot(self)` | Produz instantâneo de estado para UI, CLI ou diagnóstico, sem alterar a topologia. |
| `MicrophoneMeter._loop(self)` | Executa ciclo de leitura/atualização contínua com possibilidade de encerramento. |
| `MicrophoneMeter.close(self)` | Encerra assinaturas/eventos/captura e libera recursos associados ao objeto. |

#### `ui/bam_output_devices.py` — Dispositivos e seleção física

Listagem dinâmica de saídas e microfones. O Monitor é selecionado pela API atual via `ui/bam_transport.py`, não por serviço antigo.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `_call(argv, timeout, allow_failure)` | Rotina de bam_output_devices: processa call, usada pelo fluxo do módulo para manter seu estado consistente. |
| `_list_json(category)` | Consulta ou organiza dados atuais, sem assumir identificadores fixos de dispositivos/aplicativos. |
| `_parse_devices(raw, prefix)` | Interpreta/normaliza dados recebidos do PipeWire, API ou preferências. |
| `parse_physical_outputs(raw)` | Interpreta/normaliza dados recebidos do PipeWire, API ou preferências. |
| `parse_microphones(raw)` | Interpreta/normaliza dados recebidos do PipeWire, API ou preferências. |
| `list_physical_outputs()` | Consulta saídas atuais e prepara opções para o seletor Monitor. |
| `list_microphones()` | Consulta ou organiza dados atuais, sem assumir identificadores fixos de dispositivos/aplicativos. |
| `default_microphone()` | Rotina de bam_output_devices: processa default microphone, usada pelo fluxo do módulo para manter seu estado consistente. |
| `_require_fresh_selection(name, choices)` | Valida invariantes e disponibilidade de recursos antes de prosseguir. |
| `select_primary_microphone(name)` | Explicitly change the default capture source; no app stream is moved. |
| `selected_microphone()` | Determina microfone atualmente selecionado nas configurações. |
| `selected_devices(kind)` | Monta representação dos dispositivos selecionados por categoria. |
| `parse_microphone_volume(text)` | Extract the first channel's observed Pulse volume (no inferred value). |
| `read_microphone_volume(name)` | Read the explicitly selected physical source; no signal capture here. |
| `set_microphone_volume(name, percent)` | Change input capture gain on the *current default microphone* only. |

#### `ui/bam_transport.py` — Transporte cliente–API

Mensagens pelo socket UNIX, serialização, timeout e tratamento de resposta.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `socket_path()` | Resolve endereço do socket UNIX da API sem exigir serviços antigos. |
| `request(operation, **fields)` | Envia requisição JSON de uma operação ao controlador e interpreta resposta/erro. |
| `snapshot()` | Produz instantâneo de estado para UI, CLI ou diagnóstico, sem alterar a topologia. |
| `discover()` | Executa a descoberta dinâmica de aplicativos e saídas, gerando dados para o seletor. |

#### `ui/bam_ui.py` — Interface principal GTK4

Layout responsivo, criação e manutenção de cartões, arraste, seleção de destino, controles e feedback.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `responsive_card_height(window_height)` | Use the height above the pinned I/O rows instead of leaving a gap. |
| `available_workspace_width(window_width)` | Fill the window, without a hard-coded maximum in maximized mode. |
| `responsive_card_width(window_width, count)` | Keep card/fader proportions; expand modestly on wide screens. |
| `output_compact_mode(window_width)` | Decide se o layout de saídas deve ficar compacto conforme largura disponível. |
| `channel_apps(channel)` | Show member applications sharing one real channel (legacy-compatible). |
| `channel_meter_destinations(channel, discovered)` | Real sink destinations across all applications assigned to this output. |
| `visible_channel_keys(order, channels, only_active)` | Stable strip order; filtering never changes routing or stored channels. |
| `channel_meter_peak(peak, volume, enabled)` | Estimated post-fader amplitude from a real pre-fader channel peak. |
| `check()` | Verifica pré-condições sem realizar alterações persistentes. |
| `start_gui()` | Cria e executa a janela GTK4, cartões, sinalização de eventos e ações do usuário. |
| `start_gui.hbox(spacing)` | Cria container Gtk.Box horizontal com espaçamento definido. |
| `start_gui.vbox(spacing)` | Cria container Gtk.Box vertical com espaçamento definido. |
| `start_gui.label(value, *css, xalign)` | Cria label Gtk com texto, classes CSS e alinhamento configuráveis. |
| `start_gui.icon_button(name, tooltip)` | Cria botão Gtk com ícone e tooltip acessíveis. |
| `start_gui.clear_box(box)` | Remove recursos selecionados, conferindo propriedade/validade antes de modificar o estado. |
| `start_gui.icon_for_app(app_key)` | Best-effort GNOME desktop icon with a safe generic fallback. |
| `start_gui.make_drag_source(widget, kind, key, can_prepare)` | One GTK4 drag source per surface, with explicit child priority. |
| `start_gui.SegmentedMeter.__init__(self, orientation)` | Prepara estado interno do controlador, widgets ou serviço sem assumir dispositivos/aplicativos particulares. |
| `start_gui.SegmentedMeter.set_peak(self, peak)` | Aplica uma seleção ou preferência do usuário, validando destino e estado existente. |
| `start_gui.SegmentedMeter._draw(self, area, cr, width, height)` | Desenha segmentos/indicadores visuais do medidor com os valores recentes. |
| `start_gui.ChannelStrip.__init__(self, window, channel)` | Prepara estado interno do controlador, widgets ou serviço sem assumir dispositivos/aplicativos particulares. |
| `start_gui.ChannelStrip.may_start_channel_drag(self, x, y)` | Reject drags that start on app icons or interactive controls. |
| `start_gui.ChannelStrip.on_channel_drag_begin(self, _source, _drag)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.ChannelStrip.on_channel_drag_end(self, _source, _drag, _delete_data)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.ChannelStrip.on_channel_drag_cancel(self, _source, _drag, _reason)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.ChannelStrip.on_drag_enter(self, _target, x, _y)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.ChannelStrip.on_drag_motion(self, _target, x, _y)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.ChannelStrip.on_drag_leave(self, _target)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.ChannelStrip.on_drop(self, _target, value, x, _y)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.ChannelStrip.update_input_peak(self, peak)` | Atualiza o estado exibido usando dados recentes, minimizando alterações redundantes. |
| `start_gui.ChannelStrip.update_gain_meters(self)` | Atualiza o estado exibido usando dados recentes, minimizando alterações redundantes. |
| `start_gui.ChannelStrip.cancel(self)` | Cancela operação pendente do cartão, impedindo atualização visual tardia. |
| `start_gui.ChannelStrip.on_link_toggle(self, button)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.ChannelStrip.on_fader(self, scale, field)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.ChannelStrip.queue(self, patch)` | Enfileira alterações de volume/estado do cartão para aplicação posterior. |
| `start_gui.ChannelStrip.flush(self)` | Envia alterações pendentes para o backend e marca revisão aplicada. |
| `start_gui.ChannelStrip.on_monitor_toggle(self, button)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.ChannelStrip.on_stream_toggle(self, button)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.ChannelStrip.sync(self, channel)` | Sincroniza cartão com estado confirmado preservando edições locais mais recentes. |
| `start_gui.ChannelStrip.show_settings(self, *_)` | Abre configurações do cartão, incluindo seleção de destino virtual. |
| `start_gui.ChannelStrip.show_settings.output_changed(widget, _property)` | Reage à escolha de saída virtual no seletor do cartão. |
| `start_gui.ChannelStrip.rename(self, text)` | Atualiza nome livre do cartão sem alterar seu slot de áudio. |
| `start_gui.MixerWindow.__init__(self, app)` | Prepara estado interno do controlador, widgets ou serviço sem assumir dispositivos/aplicativos particulares. |
| `start_gui.MixerWindow.on_workspace_width(self, *_)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.MixerWindow.update_workspace_width(self, force)` | Atualiza o estado exibido usando dados recentes, minimizando alterações redundantes. |
| `start_gui.MixerWindow.on_meter_frame(self, _widget, _clock)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.MixerWindow.update_meters(self)` | Atualiza o estado exibido usando dados recentes, minimizando alterações redundantes. |
| `start_gui.MixerWindow.notice(self, message, error)` | Mostra status/erro na interface do BAM ao usuário. |
| `start_gui.MixerWindow.is_linked(self, key)` | Verifica se os dois controles de ganho estão vinculados proporcionalmente. |
| `start_gui.MixerWindow.get_link_ratio(self, key)` | Consulta ou organiza dados atuais, sem assumir identificadores fixos de dispositivos/aplicativos. |
| `start_gui.MixerWindow.persist_preferences(self)` | Agenda persistência das preferências visuais do mixer. |
| `start_gui.MixerWindow._flush_preferences(self)` | Grava preferências pendentes em arquivo de configuração. |
| `start_gui.MixerWindow.save_link(self, key, enabled, ratio)` | Persiste o estado de forma controlada, evitando alteração parcial de arquivos. |
| `start_gui.MixerWindow.on_filter_toggle(self, button)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.MixerWindow.work(self, fn, callback, realtime, transfer, audit)` | Agenda solicitação de API em tarefa assíncrona sem bloquear o GTK. |
| `start_gui.MixerWindow.work.task()` | Executa operação em segundo plano e encaminha resultado para a interface. |
| `start_gui.MixerWindow.tick(self)` | Executa atualização periódica de interface e medidores em cadência controlada. |
| `start_gui.MixerWindow.schedule_gain_readback(self)` | Coalesce confirmation reads; NEVER debounce real-time gain writes. |
| `start_gui.MixerWindow._gain_readback(self)` | Revalida volumes confirmados evitando o efeito de fader voltar de posição. |
| `start_gui.MixerWindow.refresh(self)` | Solicita atualização do estado visível a partir da API. |
| `start_gui.MixerWindow.load_display_state(self)` | Recupera ordem e opções de apresentação anteriormente salvas. |
| `start_gui.MixerWindow.refresh_microphone_display(self, result)` | Atualiza o estado exibido usando dados recentes, minimizando alterações redundantes. |
| `start_gui.MixerWindow.on_device_popover_visible(self, popover, _param, kind)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.MixerWindow.render_device_choices(self, kind, result)` | Atualiza elementos visuais sem modificar diretamente o grafo de áudio. |
| `start_gui.MixerWindow.on_choose_device(self, button, kind, name)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.MixerWindow.on_choose_device.change()` | Recebe mudança em dispositivo/controle e solicita atualização ao backend. |
| `start_gui.MixerWindow.on_choose_device.finished(result)` | Recebe confirmação de operação concluída e reflete resultado na UI. |
| `start_gui.MixerWindow.on_choose_device.task()` | Executa operação em segundo plano e encaminha resultado para a interface. |
| `start_gui.MixerWindow.sync_microphone_volume(self, name, value)` | Atualiza o estado exibido usando dados recentes, minimizando alterações redundantes. |
| `start_gui.MixerWindow.on_mic_volume_move(self, scale)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.MixerWindow.flush_microphone_volume(self)` | Aplica ganho pendente do microfone selecionado. |
| `start_gui.MixerWindow.flush_microphone_volume.completed(result)` | Recebe resultado da operação de fundo e concilia estado com UI. |
| `start_gui.MixerWindow.on_master_move(self, scale)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.MixerWindow.flush_master(self)` | Aplica nível Master Monitor mantendo coerência visual. |
| `start_gui.MixerWindow.flush_master.completed(result)` | Recebe resultado da operação de fundo e concilia estado com UI. |
| `start_gui.MixerWindow.copy_obs_source(self, _button)` | Copy only the local virtual source name; no audio/API action. |
| `start_gui.MixerWindow.on_stream_master_move(self, scale)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.MixerWindow.flush_stream_master(self)` | Aplica nível Master Stream para captura OBS. |
| `start_gui.MixerWindow.flush_stream_master.completed(result)` | Recebe resultado da operação de fundo e concilia estado com UI. |
| `start_gui.MixerWindow.sync_stream_master(self, state)` | Atualiza o estado exibido usando dados recentes, minimizando alterações redundantes. |
| `start_gui.MixerWindow.sync_master(self, master)` | Atualiza o estado exibido usando dados recentes, minimizando alterações redundantes. |
| `start_gui.MixerWindow.render(self, result)` | Atualiza componentes visuais de acordo com dados confirmados pela API. |
| `start_gui.MixerWindow.refresh_app_shelf(self)` | Atualiza o estado exibido usando dados recentes, minimizando alterações redundantes. |
| `start_gui.MixerWindow.trace_dnd(self, event, **data)` | Opt-in actionable diagnostics for Bazzite, never disk logging. |
| `start_gui.MixerWindow.drag_active(self)` | Indica que há gesto de arraste para evitar refresh conflitante. |
| `start_gui.MixerWindow.begin_app_drag(self)` | Registra origem do arraste de aplicativo. |
| `start_gui.MixerWindow.end_app_drag(self)` | Encerra gesto de arraste e libera bloqueios visuais. |
| `start_gui.MixerWindow.schedule_post_drag_refresh(self)` | Agenda refresh após terminar o arraste para estabilizar a apresentação. |
| `start_gui.MixerWindow.flush_post_drag_refresh(self)` | Executa refresh adiado após o gesto de arraste. |
| `start_gui.MixerWindow.begin_card_drag(self, source)` | Marca o cartão arrastado e registra a ordem inicial. |
| `start_gui.MixerWindow.preview_card_hover(self, target, x, width)` | Projeta visualmente posição de destino sem persistir ordem prematuramente. |
| `start_gui.MixerWindow._flush_drag_reorder(self)` | Consolida solicitação de reordenação pendente para não processar hovers repetidos. |
| `start_gui.MixerWindow._move_dragged_card(self, order)` | Single GTK4 layout operation: neighboring cards shift immediately. |
| `start_gui.MixerWindow._commit_card_drag(self)` | Persiste a nova ordem de cartões após confirmação do gesto. |
| `start_gui.MixerWindow.end_card_drag(self, source)` | Finaliza o arraste de cartão e reabilita atualizações normais. |
| `start_gui.MixerWindow._restore_card_order(self, order)` | Restaura ordem anterior se uma reordenação não puder ser confirmada. |
| `start_gui.MixerWindow.on_strip_drop(self, _target, text, x, y)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.MixerWindow.handle_card_drop(self, text, target, x, width)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.MixerWindow.paint_transfer_preview(self)` | Move icons immediately; keep audio routing independently verified. |
| `start_gui.MixerWindow.begin_transfer_preview(self, source, target)` | Realça origem e destino durante prévia de transferência de app. |
| `start_gui.MixerWindow.cancel_transfer_preview(self, source)` | Desfaz realce caso o usuário cancele a movimentação. |
| `start_gui.MixerWindow.request_app_transfer(self, source, target, force)` | The same guarded transfer path for drag/drop and the app picker. |
| `start_gui.MixerWindow.confirm_activation_for_transfer(self, source, target)` | Activation is an explicit user decision, never an implicit DnD side effect. |
| `start_gui.MixerWindow.confirm_activation_for_transfer.answered(dlg, response)` | Trata resposta de confirmação de modal GTK e executa ação apropriada. |
| `start_gui.MixerWindow.confirm_activation_for_transfer.answered.activated(result)` | Reage à confirmação da ativação do cartão de destino. |
| `start_gui.MixerWindow.submit_app_transfer(self, source, target, newly_activated)` | Solicita mudança de aplicativo para destino final, com política latest-wins. |
| `start_gui.MixerWindow.submit_app_transfer.completed(result)` | Recebe resultado da operação de fundo e concilia estado com UI. |
| `start_gui.MixerWindow.verify_app_transfer(self, member, destination, token, attempt)` | Valida invariantes e disponibilidade de recursos antes de prosseguir. |
| `start_gui.MixerWindow.verify_app_transfer.completed(result)` | Recebe resultado da operação de fundo e concilia estado com UI. |
| `start_gui.MixerWindow.refresh_discovery(self)` | The add-output action is independent of app discovery. |
| `start_gui.MixerWindow.add_channel(self)` | Solicita criação de cartão dentro do limite de oito destinos virtuais. |
| `start_gui.MixerWindow.add_channel.answered(_dialog, response)` | Trata resposta de confirmação de modal GTK e executa ação apropriada. |
| `start_gui.MixerWindow.mutate_fader(self, callback, **fields)` | Encaminha alteração de fader preservando estado e ordem de revisões. |
| `start_gui.MixerWindow.mutate_fader.completed(result)` | Recebe resultado da operação de fundo e concilia estado com UI. |
| `start_gui.MixerWindow.mutate(self, operation, callback, transfer, **fields)` | Solicita mutação de API não associada diretamente aos faders. |
| `start_gui.MixerWindow.mutate.completed(result)` | Recebe resultado da operação de fundo e concilia estado com UI. |
| `start_gui.MixerWindow.set_channel_enabled(self, key, enabled, owner)` | Aplica uma seleção ou preferência do usuário, validando destino e estado existente. |
| `start_gui.MixerWindow.set_channel_enabled.answered(_dialog, response)` | Trata resposta de confirmação de modal GTK e executa ação apropriada. |
| `start_gui.MixerWindow.refresh_app_picker(self, force)` | Update an open selector only when its visible content changes. |
| `start_gui.MixerWindow.refresh_app_picker.restore_scroll()` | Restaura posição de rolagem após atualizar seletor. |
| `start_gui.MixerWindow.request_app_picker_discovery(self)` | Refresh on a GUI/Pulse application life-cycle event, not a timer. |
| `start_gui.MixerWindow.request_app_picker_discovery.task()` | Executa operação em segundo plano e encaminha resultado para a interface. |
| `start_gui.MixerWindow.request_app_picker_discovery.deliver(result)` | Entrega resultado de descoberta à lista de aplicativos da interface. |
| `start_gui.MixerWindow.schedule_app_picker_discovery(self)` | Coalesce bursts of stream/client and GNOME application events. |
| `start_gui.MixerWindow._app_picker_event_flush(self)` | Agrupa eventos pendentes e atualiza lista de aplicativos somente quando necessário. |
| `start_gui.MixerWindow.request_select_apps(self, channel, owner)` | Searchable, live app picker; never a primary/secondary app model. |
| `start_gui.MixerWindow.request_select_apps.cleanup(*_)` | Libera recursos e handlers temporários de um seletor/modal. |
| `start_gui.MixerWindow.request_select_apps.on_picker_close(_dialog)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.MixerWindow.request_select_apps.on_picker_response(dlg, _response)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.MixerWindow.request_remove_app(self, channel, member, owner)` | Any app can leave, including the old first member. |
| `start_gui.MixerWindow.request_remove_app.answered(_dialog, response)` | Trata resposta de confirmação de modal GTK e executa ação apropriada. |
| `start_gui.MixerWindow.confirm_remove(self, key, owner)` | Solicita confirmação de exclusão de cartão ou associação. |
| `start_gui.MixerWindow.confirm_remove.answered(_dialog, response)` | Trata resposta de confirmação de modal GTK e executa ação apropriada. |
| `start_gui.MixerWindow.show_page(self)` | Update channels without touching existing DnD gestures. |
| `start_gui.MixerWindow.on_close(self, *_)` | Callback de interface acionado por um evento; atualiza o estado/UI ou solicita operação ao backend. |
| `start_gui.App.__init__(self)` | Prepara estado interno do controlador, widgets ou serviço sem assumir dispositivos/aplicativos particulares. |
| `start_gui.App.do_activate(self)` | Ativa a janela do aplicativo GTK e evita duplicação indevida. |
| `main()` | Interpreta argumentos de linha de comando e executa a ação solicitada. |

#### `ui/diagnosticar_estabilidade.py` — Ui/diagnosticar estabilidade.py

Funções auxiliares desta unidade do projeto; usar em conjunto com os módulos indicados no código.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `identify_process(cmdline_bytes)` | Obtém identidade do processo para medição de CPU sem identificar apps obrigatórios. |
| `parse_proc_stat(line)` | Interpreta/normaliza dados recebidos do PipeWire, API ou preferências. |
| `collect_processes(proc_root)` | Coleta informações dos processos do usuário no /proc para amostragem. |
| `proc_deltas(previous, current, elapsed, ticks_per_second, page_size)` | Calcula variação de CPU e memória entre dois snapshots de processos. |
| `pactl_count(arguments)` | Conta objetos PipeWire para estimativa de carga de áudio. |
| `audio_graph_snapshot()` | Fotografa quantidade e tipos de objetos do grafo de áudio. |
| `main(argv)` | Interpreta argumentos de linha de comando e executa a ação solicitada. |

#### `ui/diagnosticar_medidores.py` — Ui/diagnosticar medidores.py

Funções auxiliares desta unidade do projeto; usar em conjunto com os módulos indicados no código.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `scan(samples, interval, out)` | Atualiza catálogo de fluxos de reprodução ativos usando JSON do pactl. |
| `main()` | Interpreta argumentos de linha de comando e executa a ação solicitada. |

#### `ui/diagnosticar_transferencia.py` — Ui/diagnosticar transferencia.py

Funções auxiliares desta unidade do projeto; usar em conjunto com os módulos indicados no código.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `pulse_list(what)` | Consulta listagem atual de objetos do servidor PulseAudio compatível. |
| `audit(member)` | Produz relatório somente de leitura para associação/transferência de aplicativo. |

#### `ui/drag_model.py` — Modelo de Drag & Drop

Conciliação de destinos e ordenação ao arrastar cartões e mover aplicativos.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `drag_payload(kind, identifier)` | Never transport shell commands or file paths in GTK drag messages. |
| `parse_payload(text)` | Interpreta/normaliza dados recebidos do PipeWire, API ou preferências. |
| `reorder(order, source, target, before)` | Move exactly one existing channel relative to another; keep identities. |
| `reconcile_order(saved, available)` | Restore user arrangement, append new outputs once, remove deleted keys. |
| `LiveCardDrag.__init__(self)` | Prepara estado interno do controlador, widgets ou serviço sem assumir dispositivos/aplicativos particulares. |
| `LiveCardDrag.begin(self, order, source)` | Inicia arraste visual preservando ordem original para possível rollback. |
| `LiveCardDrag.hover(self, target, before)` | Simula posição de destino durante movimento do ponteiro. |
| `LiveCardDrag.commit(self)` | Confirma ordem selecionada após o usuário concluir o arraste. |
| `LiveCardDrag.end(self)` | Encerra operação de arraste e limpa estado transitório. |

#### `ui/interaction_state.py` — Estado de interação

Proteção contra resultados de operações antigas e atualização visual concorrente.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `FaderConvergence.__init__(self)` | Prepara estado interno do controlador, widgets ou serviço sem assumir dispositivos/aplicativos particulares. |
| `FaderConvergence.edit(self, patch)` | Registra edição local de fader e sua revisão para evitar readback atrasado. |
| `FaderConvergence.issue(self, patch)` | Marca requisição de controle emitida para comparar com próximas confirmações. |
| `FaderConvergence.reply(self, patch, success, revisions)` | Incorpora resposta da API apenas se corresponder à revisão atual. |
| `FaderConvergence.reconcile(self, saved, in_flight, queued)` | Processa eventos de mudança de fluxos e descarregamento de pontes. |
| `project_associations(channels, moving)` | Copy channel profiles and apply visual-only, pending user transfers. |

#### `ui/ui_preferences.py` — Preferências da interface

Persistência e leitura de opções visuais não dependentes do áudio.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `settings_path()` | Determina arquivo de preferências de apresentação da UI. |
| `normalize(data)` | Valida e normaliza estrutura de preferências/canais para a interface. |
| `load_preferences(path)` | Carrega preferências visuais persistidas do usuário. |
| `save_preferences(data, path)` | Persiste o estado de forma controlada, evitando alteração parcial de arquivos. |

#### `ui/viewmodel.py` — Estado de apresentação

Transformação do estado do backend em dados exibidos pela interface.

| Função / assinatura | Papel na arquitetura |
|---|---|
| `status_badge(channel)` | Retorna descrição visual do estado de um canal para exibição. |
| `ordered_channels(channels)` | Stable, visible-first channel ordering; no changes to underlying preferences. |
| `new_applications(discovered, channels)` | Detecta aplicativos recém-identificados que ainda não têm cartão. |
| `volume_text(value)` | Formata valor numérico de ganho para exibição textual. |
| `summary(channels)` | Resume cartões e estado associado para UI ou relatório. |
| `proportional_link(old_primary, old_secondary, new_primary)` | Keep the secondary fader proportional without exceeding the API's 0..100 range. |
| `link_anchor(monitor, stream, last_monitor, last_stream, previous)` | Persist a positive Monitor:Stream ratio, unaffected by zero crossing. |
| `link_anchor.positive(n)` | Assegura denominador/âncora positiva no cálculo de vínculo proporcional. |
| `linked_value(anchor, moved_field, moved_value)` | Secondary gain from fixed positive ratio, including 0 -> positive. |

### Notas para manutenção

- Os campos, erros e limites de tempo exatos estão definidos no código. Uma função auxiliar pode lançar `AudioError`, `RuntimeError`, `OSError`, `ValueError` ou retornar valor de erro dependendo do módulo.
- Priorizar testes para fluxos reais de diferentes executáveis; não utilizar nomes fixos de browsers, microfones ou headsets.
- A UI contém callbacks aninhados dentro de `start_gui()`; seu ciclo de vida segue a janela GTK, por isso não devem ser chamados diretamente fora dessa função.
- `pool/` instala configurações permanentes: ele não deve ser invocado pela rotina de Drag & Drop ou a cada login.
- Futuros módulos devem acrescentar documentação de assinatura, efeitos colaterais, operações de rollback e testes correspondentes neste arquivo.
- **Inventário:** 400 funções e callbacks Python indexados neste snapshot.


### Canal dedicado Chat (v0.9.38.23)

Chat é o nono canal com sink `bam_chat`, Monitor e Stream individuais, volumes independentes e nome livre no cartão. Não altera o canal Browser/Game nem move automaticamente aplicativos. Depois de instalar a declaração do sink e entrar novamente na sessão, associe o Discord ou aplicativo de chat desejado pelo seletor ou Drag & Drop. Se o sink Chat ainda estiver pendente de carregamento, o cartão é indicado como aguardando sink e não aceita roteamento, evitando silêncio. O limite de aplicativos associados por canal permanece oito; o número de canais passou para nove.


### API de catálogo de plugins (v0.9.38.24)

- `plugins.set_folder(folder)`: registra caminho absoluto de pesquisa escolhido, persistido em plugins.json
- `plugins.scan()`: cataloga itens LV2/LADSPA/CLAP/VST3 Linux na pasta e subpastas, sem executar plugins e sem seguir links simbólicos
- `plugins.add(channel, plugin_id)`: inclui uma etapa da cadeia do cartão, obrigatoriamente em bypass
- `plugins.remove(channel, position)`: remove etapa da cadeia, sem alterar roteamento de áudio
- `plugins.bypass(channel, position, True)`: mantém bypass; desativar bypass sem DSP disponível é recusado
- `plugins.save_preset` / `load_preset`: salva e recupera a cadeia em bypass obrigatório
- `plugins.status()`: expõe catálogo, cadeias, presets e sinalizador `dsp_enabled: false`
- `tools/bam-plugins.py`: CLI local equivalente; não necessita GTK, PipeWire ou conexão de áudio

**Limitação atual explícita:** o gerenciamento está pronto, mas ainda não há host LV2/LADSPA, execução de efeitos, parâmetros editáveis nem renderização da interface de plugins. Não confundir arquivo catalogado com plugin de áudio funcionando.


### LADSPA mono offline (v0.9.38.25)

- `ladspa_host.render(plugin_id, infile, outfile, gain, timeout)`: valida plugin LADSPA selecionado, lê WAV PCM mono/16 bits, executa subprocesso isolado e escreve outro WAV com proteção contra sobrescrita; nunca altera a rota PipeWire
- `ladspa_host._worker(library, rate, frames_count, gain)`: recebe PCM float32 via stdin, aplica limites de CPU/memória e chama o host LADSPA no filho
- `ladspa_host._run_native(library, frames, sample_rate, gain)`: acessa ABI LADSPA (instantiate, connect_port, activate, run, deactivate, cleanup) e só aceita 1 porta de entrada e 1 de saída de áudio, com no máximo um controle de entrada

**Restrições:** arquivo até 10 s, WAV mono PCM16, 8–192 kHz; somente biblioteca LADSPA Linux confiável catalogada na pasta escolhida. Execução separada isola travamento do plugin do controlador BAM, mas **não protege contra ações maliciosas de uma biblioteca de terceiros**. Nenhum efeito modifica áudio ao vivo; bypass continua obrigatório.


### LADSPA estéreo e índices de portas (v0.9.38.26)

- `ladspa_host.render(plugin_id, infile, outfile, gain=1.0, timeout=8.0, controls=None)`: processa WAV PCM16 mono/estéreo em subprocesso, com `controls` sendo mapa de porta numérica para valor, e retorna channels/sample_rate
- `ladspa_host._run_native(library, channels, sample_rate, gain, controls)`: opera LADSPA mono em uma ou duas instâncias; plugins estéreo usam uma instância compartilhada para dois canais
- `ladspa_host._validated_controls(gain, controls)`: rejeita portas/valores inválidos, não finitos ou excessivos
- `ladspa_host._worker(..., channels, controls)`: protocolo float32 intercalado entre o processo pai e o host filho

A ordem de portas e seus controles são específicos de cada biblioteca. Sem leitura de hints, valores-padrão LADSPA não são inferidos. Bypass ao vivo e Monitor/Stream seguem separados deste host de testes offline.
