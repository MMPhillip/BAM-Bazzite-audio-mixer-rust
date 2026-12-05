# BAM — Bazzite Audio Mixer

> **Linha em preparação: v0.9.38.26 (Python/GTK4 + PipeWire)** — snapshot consolidado de desenvolvimento. O antigo protótipo Rust está preservado em `archive/legacy-rust-2026-11`, mas **não faz parte do aplicativo atual**.

O BAM controla canais de áudio virtuais, com mixagens independentes **Monitor** e **Stream**, faders por canal, associação de aplicativos/fluxos e seleção de dispositivo de saída sem dependência de fabricante ou aplicativo.

## Otimização da interface (v0.9.38.16)

A sincronização de status a cada 2 segundos evita chamadas GTK redundantes quando nomes, textos, volumes, estado dos botões e classes CSS permanecem iguais. São alterações apenas de apresentação: o caminho imediato dos faders, o motor PipeWire, as capturas de medidores e o Drag & Drop não foram modificados. Testes de não-operação validam o comportamento sem GTK. Ainda é necessária medição no hardware real; esta revisão não garante a eliminação de travamentos do GNOME.

**Próxima etapa arquitetural:** concluir e estabilizar esta linha Python/GTK4 antes de criar repositório independente para motor Rust. Não há migração Rust nesta versão.

## Medidores eficientes (v0.9.38.17)

O frame clock continua lendo os picos medidos em tempo real. Uma atualização do desenho GTK só é solicitada quando muda o número de LEDs visivelmente acesos; variações menores não provocam pintura redundante. O valor mais recente do pico continua disponível para o desenho seguinte. Quando o áudio silencia e a barra muda, ela apaga imediatamente. Não há redução artificial da taxa de leitura, nem alterações em faders, Drag & Drop, API ou PipeWire. Testes independentes de hardware verificam a regra visual. Ganho efetivo de CPU ainda depende de validação no Bazzite.

## Atualização sucessiva sem perder backups (v0.9.38.18)

**Novo comando:** `tools/bam-upgrade-repeatable.py` substitui `tools/bam-upgrade.py` para atualizações a partir desta versão. O atualizador antigo continua no repositório exclusivamente para reversão de sua própria transação legada; não o use para a v0.9.38.18.

Feche a janela BAM, pare o serviço e faça um backup portátil dos perfis. Então:

```bash
systemctl --user stop bam-mixer-v0938.service
python3 tools/bam-upgrade-repeatable.py --check
python3 tools/bam-upgrade-repeatable.py --upgrade
systemctl --user start bam-mixer-v0938.service
```

Cada nova atualização guarda uma cópia integral verificada em `~/.local/state/bam-upgrade-v0938/transactions/VERSAO/previous-app`. O manifesto antigo `upgrade-manifest.json` e o backup legado `previous-app` são preservados. `--history` mostra as transações, e `--rollback` restaura **somente a atualização sucessiva mais recente**, validando hashes antes de modificar qualquer arquivo. Faça rollback apenas após fechar a UI e parar o serviço. A ferramenta não altera o pool, PipeWire, masters, GNOME nem os perfis pessoais.

O teste em Bazzite real ainda está pendente; simulações de GitHub Actions não provam ausência de falhas na máquina.

## Atualização com um arquivo (v0.9.38.19)

Não é mais necessário baixar o ZIP manualmente, localizar a pasta e chamar o atualizador dentro dela. Com o repositório público:

```bash
mkdir -p "$HOME/Downloads"
curl -fL https://raw.githubusercontent.com/MMPhillip/BAM-Bazzite-audio-mixer-rust/main/tools/bam-fetch-update.py -o "$HOME/Downloads/bam-fetch-update.py"
python3 "$HOME/Downloads/bam-fetch-update.py" --inspect
```

`--inspect` baixa um pacote temporário em HTTPS e informa versões instalada/remota; não executa o atualizador e não modifica arquivos locais. Para atualizar, feche a interface BAM, interrompa o serviço e siga:

```bash
systemctl --user stop bam-mixer-v0938.service
python3 "$HOME/Downloads/bam-fetch-update.py" --check
python3 "$HOME/Downloads/bam-fetch-update.py" --upgrade
systemctl --user start bam-mixer-v0938.service
```

O bootstrap executa o atualizador sucessivo com código correspondente à versão baixada, valida entradas ZIP contra caminhos maliciosos/links simbólicos e não reinicia áudio ou serviços por conta própria. **Execute `--upgrade` somente após `--check` bem-sucedido.** Se a versão já estiver instalada ou houver alteração não prevista, a pré-checagem recusa a operação. Backups e histórico continuam sob responsabilidade de `bam-upgrade-repeatable.py`.

## Recuperação da API com perfil antigo (v0.9.38.20)

Uma associação antiga de `gnome-shell` no canal Game fazia o serviço encerrar com `Protected/internal app: it cannot become a channel`, e a interface exibia `API OFFLINE`. A partir desta versão, o backend detecta apenas associações de aplicativos internos proibidos, cria uma **cópia exata do perfil original** (`channels.before-protected-fix-*.json`) e remove somente esses membros. Mantém identidade, nome, slot, volume e os outros aplicativos de cada canal. O importador de perfis legados também filtra membros internos sem modificar o perfil de origem. Configurações não relacionadas ou malformadas continuam sujeitas à validação estrita, sem sobrescrever dados silenciosamente.

**Importante:** a atualização de código não inicia ou reinicia serviços. Para instalações com API offline, feche a interface, execute o atualizador da versão e só então reinicie manualmente `bam-mixer-v0938.service`. A correção ainda requer teste no Bazzite real.

## Recuperação de alias duplicado no Monitor (v0.9.38.21)

Foi observado no Bazzite que `mon:game` e `str:browser` apontavam simultaneamente ao módulo `536870925`, embora o módulo fosse de fato a ponte `str:browser`. No próximo início do controlador, quando encontra **um único dono verificado** por ID duplicado, o BAM preserva o módulo original, salva o registro antigo e remove apenas a referência falsa. Não descarrega os módulos de outros aplicativos nem reinicia o PipeWire. Referências ambíguas continuam bloqueadas. Os testes reproduzem exatamente o par de IDs observado. A correção precisa ser validada no sistema real antes de ser considerada estável.

## Verificação de destino Monitor durante troca de saída (v0.9.38.22)

Corrige uma falha observada no Bazzite: `Fluxo da ponte não corresponde à saída registrada: mon:browser novo`. Após criar a ponte, o PipeWire/WirePlumber pode apresentar temporariamente um fluxo na saída antiga ou padrão antes de concluir a negociação. O BAM aguarda dentro do prazo máximo já existente (3 segundos), sempre verifica a identidade do módulo e **só aceita um único fluxo conectado à saída solicitada**. Se o destino continuar divergente, recusa a troca e informa índices esperado/observado, sem direcionar o áudio para um dispositivo não solicitado. Nenhuma nova manipulação automática de módulos, reinício do PipeWire ou alteração nos ganhos foi introduzida. Testes automatizados não substituem uma validação na sessão real.

## Nono canal Chat, sem substituir o pool original (v0.9.38.23)

O BAM agora suporta **nove canais virtuais independentes**, preservando `bam_browser`, `bam_music`, `bam_system`, `bam_game` e `bam_aux_1` até `bam_aux_4`; adiciona `bam_chat`. Os canais personalizados antigos continuam com os mesmos IDs, apps, volumes e slots. Em um perfil antigo, o novo cartão **Chat** é acrescentado automaticamente e vazio (`apps=[]`), permitindo associar Discord ou outro aplicativo pela interface depois que o sink estiver pronto. O limite de oito aplicativos **por cartão** não muda.

**Migração sem interromper o áudio:** o atualizador principal troca somente backend e UI; não modifica o arquivo PipeWire antigo. Um instalador separado adiciona `97-bam-chat.conf`, sem reiniciar serviços, sem executar `pactl load-module` e sem descarregar pontes. A versão nova mantém os oito canais antigos operacionais mesmo antes de `bam_chat` aparecer, exibe Chat como aguardando o sink e recusa transferências para Chat enquanto ele estiver ausente.

Baixe novamente o iniciador de atualização atualizado, feche o BAM e execute:

```bash
curl -fL https://raw.githubusercontent.com/MMPhillip/BAM-Bazzite-audio-mixer-rust/main/tools/bam-fetch-update.py -o ~/Downloads/bam-fetch-update.py
systemctl --user stop bam-mixer-v0938.service
python3 ~/Downloads/bam-fetch-update.py --check
python3 ~/Downloads/bam-fetch-update.py --upgrade
python3 ~/Downloads/bam-fetch-update.py --chat-check
python3 ~/Downloads/bam-fetch-update.py --chat-install
systemctl --user start bam-mixer-v0938.service
```

Cada etapa só deve ser executada se a anterior for aprovada. O Chat será ativado no próximo login/sessão PipeWire; **não reinicie PipeWire durante áudio em uso**. Verifique a presença do novo sink após entrar novamente com `python3 ~/Downloads/bam-fetch-update.py --chat-verify` ou `pactl list short sinks | grep bam_chat`. Depois, arraste o app desejado para Chat. Não há transferência automática de Discord ou de qualquer outro aplicativo. Para desfazer somente a declaração adicional do sink, use `python3 tools/bam-enable-chat.py --rollback` de uma cópia do repositório; isso não descarrega nada ao vivo.

Os testes automatizados não comprovam funcionamento no Bazzite real. A migração foi desenhada para preservar as pontes antigas e recusar rotas para sinks inexistentes.

## Sistema de plugins Linux — fundação segura (v0.9.38.24)

O BAM começa a recuperar a arquitetura de efeitos solicitada: **LV2 e LADSPA primeiro**, suporte previsto posteriormente para CLAP/VST3 Linux e efeitos próprios. Por enquanto, os quatro formatos entram no **catálogo de arquivos**; nenhum é processado/instanciado no fluxo de áudio. Windows, Wine, Yabridge e Carla não fazem parte da solução.

A pesquisa é restrita a **uma pasta escolhida pelo usuário e suas subpastas**, salva em `~/.config/bam-mixer-v0938/plugins.json`. Links simbólicos são ignorados, sem busca automática fora da pasta. Cadeias por canal (`ch-...`) e presets persistem separadamente dos canais/volumes. Novas entradas ficam em bypass obrigatório; tentar ligar DSP que ainda não existe é recusado, sem simular processamento.

Em uma cópia do repositório:
```bash
python3 tools/bam-plugins.py folder "$HOME/MeusPluginsLinux"
python3 tools/bam-plugins.py list
python3 tools/bam-plugins.py add ch-chat lv2:NomeDoEfeito.lv2
python3 tools/bam-plugins.py save-preset ch-chat "Voz"
python3 tools/bam-plugins.py status
```
Adapte os caminhos e IDs à saída listada: `ch-chat` pode variar no perfil existente. A ferramenta pode ser usada independentemente da interface GTK. Também estão disponíveis operações de configuração via API local `plugins_status`, `plugins_folder`, `plugins_add`, `plugins_remove`, `plugins_bypass`, `plugins_save_preset`, `plugins_load_preset`.

**Ainda pendente antes de considerar plugins funcionais:** integração de host DSP nativo isolado, parâmetros de efeitos, processamento em tempo real por canal Monitor/Stream, testes de falhas/bypass sem interrupções e interface gráfica para os plugins. Não use este catálogo como se os efeitos já estivessem ativos.

## LADSPA — primeiro processamento de áudio real, fora de linha (v0.9.38.25)

`backend/ladspa_host.py` é o primeiro **host de DSP realmente funcional**. Em Linux, executa plugins LADSPA mono com 1 entrada, 1 saída e até um controle em um **processo filho separado**, para testar uma gravação WAV curta sem abrir DLLs no servidor BAM. O processo pode falhar sem derrubar a API principal e existe limite de tempo e memória. **Isso não é uma sandbox de segurança:** utilize somente plugins Linux confiáveis.

A versão aceita WAV PCM mono, 16 bits, 8–192 kHz, com até 10 segundos, e gera outro WAV sem sobrescrever a entrada. O argumento `--gain` (0 a 4) é ligado à primeira porta de controle, caso exista. Não há alterações em PipeWire, pontes, faders, Monitor/Stream, configuração de canais ou cadeia de efeitos ativos. O renderizador usa apenas plugins LADSPA `.so` dentro da pasta já escolhida em `plugins.json`, identificados como `ladspa:arquivo.so`.

Exemplo após selecionar a pasta com `tools/bam-plugins.py folder /caminho/plugins` e obter o ID com `list`:

```bash
python3 ~/.local/share/bam-mixer-v0938/backend/ladspa_host.py \
  --render --plugin "ladspa:meu-plugin.so" \
  --input "$HOME/Downloads/teste-mono.wav" \
  --output "$HOME/Downloads/teste-processado.wav" --gain 0.8
```

O teste automatizado compila uma biblioteca LADSPA real e comprova que o sinal de saída foi transformado; testa também entrada intacta, falha do subprocesso, tempo limite e bypass obrigatório ao vivo. O objetivo futuro é ampliar para estéreo, LV2, parâmetros completos, host isolado persistente e ligação às rotas Monitor/Stream **apenas após teste de estabilidade em hardware**. Nesta versão o plugin continua em bypass na interface e nenhuma cadeia toca áudio do usuário.

## LADSPA estéreo e portas de controle (v0.9.38.26)

O host LADSPA separado agora processa arquivos WAV PCM16 mono **ou estéreo** de até 10 segundos. Plugins estéreo nativos (duas entradas/saídas) processam os dois canais na mesma instância; efeitos mono são instanciados separadamente para esquerda/direita. Isso evita misturar os canais durante o processamento. O processamento é offline e não altera nenhum módulo, ponte, medidor ou fader PipeWire.

Parâmetros de controle de entrada são aceitos pelo **índice da porta LADSPA**. Para renderizar um arquivo WAV estéreo de teste, com controle 4 = 0.5 e controle 5 = 0.125:

```bash
python3 "$HOME/.local/share/bam-mixer-v0938/backend/ladspa_host.py" \
  --render --plugin "ladspa:meu-efeito.so" \
  --input "$HOME/Downloads/entrada-estereo.wav" \
  --output "$HOME/Downloads/saida-estereo.wav" \
  --gain 1.0 --controls-json '{"4":0.5,"5":0.125}'
```

Os índices dependem da implementação de cada plugin; o exemplo apenas ilustra a sintaxe. A opção `--gain` continua fornecendo o valor da primeira porta de controle, salvo quando especificada em `--controls-json`. As demais portas de controle de entrada começam em zero quando não especificadas: os valores-padrão e limites específicos de cada plugin **ainda não são extraídos dos metadados LADSPA**. Valores inválidos, não finitos, portas inexistentes e arquivos fora do limite são recusados. Continue usando somente plugins Linux confiáveis; execução em subprocesso não constitui isolamento de segurança completo.

Os testes compilam plugins LADSPA reais em C para estéreo/múltiplos parâmetros e para mono, verificando resultados por canal, preservação do WAV original e falhas sem saída parcial. **DSP em tempo real não está habilitado**; cadeias de efeitos dos canais continuam em bypass e o áudio Monitor/Stream não é alterado. Próxima etapa: metadados LADSPA (hints/escala) e host persistente com caminho de bypass estável, antes de qualquer integração ao áudio ao vivo.

## Estado do projeto

- **Pool permanente:** oito saídas `bam_browser`, `bam_music`, `bam_system`, `bam_game`, `bam_aux_1` a `bam_aux_4`, criadas pelo `pipewire-pulse.conf.d` (v0.9.33).
- **Pontes diretas:** canal Monitor → saída física selecionada; canal Stream → `bam_stream_master_v1`, com ativação sob demanda e descarregamento de pontes ociosas (v0.9.38.4).
- **Interface:** GTK4, cartões reordenáveis, Drag & Drop, volumes independentes Monitor/Stream, masters, medidores, microfone, seletor de saída, fonte OBS.
- **Roteamento genérico:** detecção dinâmica por identificadores PipeWire, sem hardcode de navegador, player, dispositivo ou headset. Apps podem escolher individualmente um canal virtual, mesmo que o processo possua outros fluxos em outro canal.
- **Entrada no GNOME:** inicialização opcional 10 segundos **após** o início da sessão gráfica, sem iniciar serviço no boot ou `Restart=always` (v0.9.38.9).
- **Restauração da saída:** modo automático ou manual, seleção dinâmica, fallback temporário para dispositivos desconectados e recuperação de pontes (v0.9.38.10).
- **Recuperação pós-login (v0.9.38.12):** eventos PipeWire reparam pontes imediatamente; nos primeiros 90 segundos, uma reconciliação a cada 2 segundos cobre eventos perdidos no início. Sem varredura permanente ou reinício do PipeWire.
- **Medidor Monitor físico (v0.9.38.11):** segue a saída efetivamente escolhida no BAM via `master_status`, mesmo quando diferente do dispositivo padrão do GNOME; o Stream continua monitorando `bam_stream_master_v1.monitor`.
- **Higiene pós-consolidação:** fonte do medidor e dispositivos da UI não executam `bamctl`; fallback do socket aponta para a API atual; diagnóstico de CPU identifica processos dinamicamente. Testes de regressão adicionados.

**Atenção:** funcionalidade observada no computador de desenvolvimento não implica suporte garantido a todas as versões do PipeWire/GTK. A v0.9.38.11 ainda precisa de validação no hardware real para troca dinâmica de saída. A v0.9.38 anterior foi utilizada em live de 17 minutos com áudio, faders, roteamento e medidores funcionais. O código aqui é um snapshot consolidado; NÃO é uma atualização automática de instalações já modificadas por hotfixes.

## Backup portátil e reinstalação do Bazzite (v0.9.38.13)

Antes de restaurar o sistema operacional, exporte os perfis (não depende do PipeWire):

```bash
python3 tools/bam-backup.py --export "$HOME/Downloads/BAM-perfis.zip"
```

Copie o arquivo para **outro dispositivo, unidade externa ou armazenamento remoto**, fora do disco a formatar. O ZIP inclui `channels.json`, `audio.json` e `known-apps.json` quando presentes, com manifesto de integridade SHA-256. Não inclui sockets, módulos PipeWire, cache ou binários.

Após instalar novamente o BAM e o pool de oito sinks, confira e restaure os perfis:

```bash
python3 tools/bam-backup.py --check /caminho/BAM-perfis.zip
python3 tools/bam-backup.py --restore /caminho/BAM-perfis.zip
```

A restauração **não sobrescreve arquivos de perfis já existentes** nem executa com o controlador ativo. Em uma instalação nova, restaure antes de iniciar o serviço; se já houver perfis, preserve-os e faça a migração manual. O identificador de saída Monitor física pode mudar após a reinstalação: revise a seleção no BAM. O modo backup não altera o PipeWire ou a UI.

## Migração reversível da instalação existente (v0.9.38.15)

A atualização **não é automática**. Feche a interface BAM e pare a API antes de migrar; o som dos canais BAM pode ser interrompido durante essa parada.

```bash
systemctl --user stop bam-mixer-v0938.service
python3 tools/bam-upgrade.py --check
python3 tools/bam-upgrade.py --upgrade
```

A ferramenta compara hashes, salva uma cópia integral do aplicativo anterior em `~/.local/state/bam-upgrade-v0938/previous-app`, e substitui o código em `~/.local/share/bam-mixer-v0938` preservando arquivos extras no novo pacote. **Não move nem apaga** `~/.config/bam-mixer-v0938`, pool PipeWire, atalhos, serviço systemd ou arquivos fora da pasta do aplicativo. O utilitário recusa links simbólicos, backups preexistentes e migração com serviço/UI ativos. Não reinstala ou reinicia o BAM por conta própria.

Depois de conferir a aplicação, inicie a API manualmente: `systemctl --user start bam-mixer-v0938.service`. Para reverter, pare novamente a interface e o serviço e execute:

```bash
python3 tools/bam-upgrade.py --rollback
```

A reversão exige hashes intactos da versão atual e do backup. Guarde também o ZIP portátil dos perfis fora do disco antes de uma reinstalação do Bazzite. Esta implementação exige validação no hardware real antes de uso em trabalho/stream.

## Instalação unificada **limpa** (v0.9.38.14)

Use em um Bazzite recém-instalado ou numa sessão sem instalação BAM anterior:

```bash
python3 tools/bam-deploy.py --check
python3 tools/bam-deploy.py --install-fresh
```

Esta instalação prepara os oito sinks do PipeWire, o backend, a UI, a unidade de usuário, o lançador, o atalho de menu e o autostart GNOME +10 segundos em uma única operação, **sem iniciar/reiniciar PipeWire ou alterar o default de áudio**. O pool entra em vigor no próximo login/boot. O serviço do BAM não fica habilitado no default.target. Para reverter com o BAM desligado:

```bash
python3 tools/bam-deploy.py --rollback
```

**Proteção importante:** essa opção não é um atualizador in-place. Se já houver qualquer arquivo controlado por outra instalação, a pré-checagem bloqueia em vez de sobrescrevê-lo. Configurações pessoais permanecem intocadas, inclusive na reversão. Em instalação limpa com perfis portáteis, faça a importação do ZIP antes de iniciar o controlador. Para instalações existentes, mantenha o procedimento antigo ou faça uma migração assistida após backup.

## Instalação de desenvolvimento (Bazzite GNOME / Wayland)

1. Leia [docs/INSTALACAO.md](docs/INSTALACAO.md), incluindo backup e recuperação.
2. Instale/verifique o **pool** de oito saídas usando `python3 pool/instalar-pool.py --check` e, se necessário, `--apply` (a configuração do PipeWire persiste após reboot).
3. Com o pool 8/8 presente e serviços antigos desativados, execute `python3 instalar.py --check` e `python3 instalar.py --apply` para instalar a interface e o backend. O instalador não habilita o serviço no boot.
4. **Opcional:** para início 10 segundos após o login GNOME, `python3 startup/instalar.py --check` e `python3 startup/instalar.py --apply`.
5. Ajuste a saída Monitor no seletor da interface ou em `python3 tools/saida-bam.py --auto` / `--list` / `--set <identificador>`.

Para reverter, restaure **primeiro** o autostart opcional com `python3 startup/instalar.py --restore`; em seguida execute `python3 instalar.py --rollback`. Nunca habilite as antigas unidades `bam-rust-*` para usar esta linha de desenvolvimento.

## Documentação separada

- [Manual de funções — detalhado](docs/MANUAL-DE-FUNCOES.md)
- [Arquitetura e ciclo de vida](docs/ARQUITETURA.md)
- [Instalação e recuperação](docs/INSTALACAO.md)
- [Histórico e decisões de projeto](docs/HISTORICO.md)
- [Guia de diagnóstico](docs/DIAGNOSTICO.md)

## Contribuir

Código-fonte da linha atual em `backend/`, `ui/`, `pool/`, `startup/` e `tools/`.
Validações estáticas e testes sem hardware: `python3 -m compileall -q backend ui pool startup tools` e `python3 -m unittest discover -s tests -v` (inclui testes de descoberta do Monitor nesta revisão).

Nenhum caminho obrigatório para G435, Zen, VLC, Discord ou outro aplicativo/dispositivo deve ser introduzido.

## Atualização a partir de instalações em uso

Não execute `instalar.py --apply` sobre uma instalação existente: o instalador é conservador e recusa sobrescrever. Em especial, uma UI legada em `~/.local/share/bam-rust/ui` pode conter correções de live que não estão nesta árvore. Faça backup e compare os arquivos instalados antes de qualquer migração. Esta branch é uma versão candidata: não substitui nem reinicia o backend em execução.
