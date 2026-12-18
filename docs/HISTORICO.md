# Histórico de desenvolvimento e decisões

[Início](../README.md) · [Arquitetura](ARQUITETURA.md) · [Diagnóstico](DIAGNOSTICO.md)

## Da 0.9.38.26 à integração da 0.9.39

O desenvolvimento do instalador consolidado avançou separadamente do checkout. O mesmo número 0.9.38.26 aparece no histórico de processamento LADSPA offline do GitHub e no instalador que serviu de base aos ajustes de áudio. Não se deve deduzir que os dois artefatos têm os mesmos arquivos.

| Pacote | Mudança e resultado |
| --- | --- |
| 0.9.38.27 | Proteção da primeira reprodução, redução gradual de ganho na transferência e espera de 45 s antes de liberar pontes ociosas. O chiado breve persistiu. |
| 0.9.38.28 | Pontes prontas para canais habilitados com associações. Reabrir rapidamente o player já evitava o ruído em alguns casos. Manter as pontes ativas não resolveu todos os casos. |
| 0.9.38.29 | A abertura direta do VLC com `PULSE_SINK` ocorreu sem chiado no ensaio relatado. Foi criado o atalho opcional **VLC via BAM**, com seleção dinâmica, suporte nativo e Flatpak e registro de movimentos. |
| 0.9.38.30 | A troca de saída passou a tentar mover as pontes do Monitor com ganho reduzido. Na primeira troca observada, Chat permaneceu na saída 130 em vez de 126 e ocorreu reconstrução de cinco pontes. As três trocas seguintes foram diretas. |
| 0.9.38.31 | Duas leituras consecutivas confirmam o conjunto. Uma ponte desviada pode ser movida novamente sem refazer as demais. O usuário confirmou a correção e relatou uso posterior sem chiado, travamentos ou falhas ao mudar de saída. |
| 0.9.39 | Interface com Cartões e Roteamento, paginação por espaço disponível, seletor de apps ampliado e painel de ganho e medição de entradas físicas. O motor da 0.9.38.31 foi mantido. |

### Alcance das verificações

- **Equipamento do usuário** — Bazzite GNOME, PipeWire e WirePlumber. A confirmação de estabilidade refere-se à 0.9.38.31 nesse ambiente. Os índices de saída acima são exemplos daquela sessão.
- **Pacote 0.9.39** — foram avaliados 14.960 casos do cálculo de layout e simulados controles, troca de abas, reordenação, persistência, instalação, atualização, reversão e roteamento. O ambiente de desenvolvimento tinha GTK 3. A renderização real com GTK 4 e o uso diário da nova interface ainda aguardam confirmação.
- **Antes da substituição** — o instalador verifica temas e monta um canal nas duas visualizações. Essa verificação não avalia a qualidade sonora nem todos os tamanhos de janela.

### Integração do código no GitHub

A árvore 0.9.39 reúne os controles GTK, o instalador consolidado e as mudanças do motor com as operações de catálogo e presets que já existiam na API. O host LADSPA continua isolado para arquivos WAV. O instalador lê `SHA256SUMS` e cria `VERSION` na pasta instalada a partir de `VERSION.txt`. A compatibilidade do atualizador foi ampliada para reconhecer a 0.9.39.

A suíte inclui recuperação de destinos ausentes sem duplicar módulos, nova tentativa exclusiva da ponte desviada, paginação, persistência, seleção de destino do VLC e isolamento do ganho de captura. O processamento em tempo real e a validação visual no equipamento permanecem em aberto.

## Origem e versões anteriores

- **Até v0.9.32.1 — legado:** BAM Python/GTK acoplado a vários serviços Rust e BAM Dual; houve travamentos na inicialização e conflitos de IDs dos módulos. Código histórico preservado na branch `archive/legacy-rust-2026-11`, não no `main`.
- **v0.9.33:** oito saídas independentes declaradas no PipeWire; base persistente validada.
- **v0.9.34–v0.9.36:** testes isolados de pontes Monitor e volumes independentes; ouvir áudio sem chiado validado nas fases simples.
- **v0.9.37:** integração inicial; consumo e startup problemáticos em alguns testes no desktop.
- **v0.9.38:** pontes sob demanda, controlador único, GTK e masters.
- **v0.9.38.1–.3:** correções da API, roteamento genérico e fade de transferência; o fade sozinho não eliminou o chiado.
- **v0.9.38.4:** **pontes diretas**, retirando barramento intermediário Monitor. A transferência sem chiado foi validada pelo usuário; esta arquitetura é requisito permanente.
- **v0.9.38.5:** proteção contra Drag & Drop rápido, atualizações concorrentes da UI.
- **v0.9.38.6:** medidor Stream/OBS apontando para o monitor do master Stream.
- **v0.9.38.7–.8:** iniciador API e compatibilidade de versões; a aplicação da v0.9.38.8 foi recusada em uma instalação por checagem muito restrita do arquivo systemd.
- **v0.9.38.9:** opcional XDG autostart GNOME, aguardando 10 segundos após login; não confundir com boot pré-login.
- **v0.9.38.10:** seletor de saída Monitor automática/manual, recuperação de dispositivo renomeado/desconectado e pontes para fluxos enviados por apps externos. Testes de código aprovados; validação de áudio no Bazzite real ainda pendente.

- **Manutenção pós-consolidação de v0.9.38.10:** remoção de chamadas legadas não utilizadas a `bamctl` na interface; fontes do medidor agora verificadas diretamente no PipeWire; fallback da API não procura socket Rust antigo; diagnóstico de desempenho sem nomes pré-definidos de aplicativos. **Não altera** a topologia das pontes diretas.

- **v0.9.38.11 (candidata):** a descoberta do medidor geral Monitor usa a saída física efetivamente selecionada no BAM (campo `master_status.name`) e valida sua fonte `.monitor`; alterações de seleção disparam nova descoberta sem bloquear a interface. A conexão da API já utiliza o socket v0.9.38. Testes unitários incluídos. A troca física e a atualização de uma instalação com hotfixes locais ainda exigem validação no Bazzite.

- **v0.9.38.12 (candidata):** recuperação pós-login limitada aos 90 segundos iniciais, a cada 2 segundos, para restabelecer pontes Monitor/Stream quando `bam_*` recebe áudio mas a assinatura de eventos não viu a conexão. Reparo manual por reseleção do Monitor validado; automatização aguarda confirmação no Bazzite.

## Regras atuais de contribuição

1. **Não reintroduzir dependência específica** de G435, Zen, VLC, Discord, Firefox ou qualquer outro programa/dispositivo.
2. **Não reintroduzir dupla ponte Monitor**, pontes intermediárias persistentes nem serviços antigos.
3. **Não tratar os 8 `bam_*` como exclusivos de apps**; são destinos técnicos configuráveis.
4. **Não iniciar a API no GRUB/Plymouth**; inicialização opcional apenas após login GNOME +10 s.
5. **Preservar controle dos faders durante arraste**; correções não devem recriar latência percebida nem 'efeito chiclete'.
6. **Respeitar saídas escolhidas por apps terceiros**, inclusive fluxos diferentes do mesmo processo.
7. **Mensurar regressões**; testes simulados não substituem validação em PipeWire real.


## v0.9.38.16 — otimização incremental da UI

Redução de setters GTK redundantes em sincronização de canais e masters a cada 2 segundos. Evita mutações desnecessárias em rótulos, tooltips, botões, sensibilidades, valores e classes CSS; mantém caminho direto de volume e medidores no frame clock, bem como o DnD existente. Sem alterações no backend, PipeWire ou autostart. Segue pendente validação no Bazzite/GNOME Wayland real.


## v0.9.38.17 — medidores, pintura sob demanda

Os leitores de PCM e o frame clock não mudam: medidores GTK desenham apenas quando o número de LEDs acesos muda. Evita redesenhos para jitter invisível; silenciamento e alterações de ganho continuam refletidos sem atraso adicional. Cartões não recalculam os dois medidores quando o pico de entrada é idêntico ao quadro anterior. Testes unitários cobrem as transições visíveis. A validar em máquina Bazzite/Wayland real.


## v0.9.38.18 — histórico de atualizações sucessivas

Novo `tools/bam-upgrade-repeatable.py` mantém cada atualização em uma transação imutável por versão, preserva a transação anterior e permite reverter uma versão por vez, mediante verificação de hashes. Backups legados não são eliminados. Exige controlador/UI parados e não altera PipeWire ou perfis pessoais. Regressões automatizadas cobrem duas atualizações e reversões sucessivas. Teste no Bazzite real pendente.


## v0.9.38.19 — bootstrap de atualização por arquivo único

O comando `tools/bam-fetch-update.py` funciona após baixar apenas um arquivo do repositório público. Ele busca o ZIP da branch main por HTTPS, valida formato, versão e entradas, e executa em pasta temporária o atualizador sucessivo correspondente à versão. `--inspect` não mexe na instalação; `--check` faz pré-checagem; `--upgrade` requer solicitação explícita e serviço/UI fechados. Preserva backup, perfis, PipeWire e histórico de versões. Requer validação em Bazzite real.


## v0.9.38.20 — recuperação de perfil protegido e API offline

Causa confirmada em Bazzite: perfil Game tinha `apps=['steam','wine64-preloader','gnome-shell']`; `manager.member_owners` rejeitava `gnome-shell` durante o boot, antes de criar `control.sock`. O backend agora repara **somente associações internas proibidas** durante a leitura do perfil, com backup exato antes da gravação atômica. Chaves de canal, volumes, saídas e outros aplicativos são mantidos. Testes cobrem preservação, idempotência, backup, falhas e bloqueio de novas associações internas. Validação de integração em Bazzite permanece pendente.


## v0.9.38.21 — alias duplicado no manifesto de pontes PipeWire

Diagnóstico real do Bazzite: `mon:game => 536870925` e `str:browser => 536870925`, enquanto módulo 536870925 corresponde ao loopback de `bam_browser.monitor` para `bam_stream_master_v1`. A inicialização agora elimina apenas o alias falso quando existe um único dono confirmado e preserva backup exato do manifesto runtime. Não descarrega a ponte compartilhada, não altera defaults ou configurações de canais, e recusa casos ambíguos. Testes unitários verificam o caso observado. Teste real com PipeWire ainda pendente.


## v0.9.38.22 — validação tolerante à estabilização da ponte Monitor

Depois da correção de IDs duplicados, foi observada a mensagem `Fluxo da ponte não corresponde à saída registrada: mon:browser novo` ao trocar saída Monitor. A verificação de um loopback recém-criado agora permite que o destino se estabilize durante a janela de espera limitada, conservando validação de identidade do módulo a cada tentativa. Nunca considera correta uma saída diferente da solicitada. Em caso de divergência persistente, a mensagem informa índices esperado/observado e preserva a recusa. Regressões incluem transição, divergência persistente, múltiplos fluxos e identidade alterada. Verificação em PipeWire/Wayland real pendente.


## v0.9.38.23 — nono canal fixo Chat e migração declarativa

Adicionado `bam_chat` ao pool de nove sinks para instalações novas e aos limites do backend/UI/medidores. Em instalações antigas de oito sinks, a atualização do aplicativo mantém os oito disponíveis e não envia áudio ao Chat enquanto `bam_chat` estiver ausente. Um utilitário separado `bam-enable-chat.py` adiciona somente o novo arquivo `97-bam-chat.conf` sem reiniciar PipeWire ou substituir a configuração dos oito sinks. O perfil Chat é acrescentado sem reatribuir nomes/slots ou aplicações existentes, com backup exato. Apps são associados ao Chat explicitamente pelo usuário. Novos testes protegem idempotência, integridade dos perfis, compatibilidade e conflitos. Validação no Bazzite real ainda pendente.


## v0.9.38.24 — fundação do sistema de plugins nativos

`backend/plugins.py` implementa catálogo passivo de LV2/LADSPA/CLAP/VST3 Linux dentro de uma pasta selecionada pelo usuário (busca recursiva sem seguir links). `plugins.json` preserva pasta, cadeias independentes por canal com bypass obrigatório e presets. `tools/bam-plugins.py` e operações API permitem gerenciamento sem tocar em módulos PipeWire ou carregar bibliotecas. LV2/LADSPA são formatos prioritários para o host DSP futuro; CLAP/VST3 ficam catalogados. Não há Wine, Yabridge, Carla ou suporte a plugins Windows. Testes garantem isolamento da interface de áudio, bloqueio de execução prematura, persistência e segurança de caminhos. Interface gráfica de gerenciamento, host nativo, execução de efeitos, isolamento e parâmetros ainda pendentes.


## v0.9.38.25 — primeira execução DSP LADSPA isolada, offline

Implementado `backend/ladspa_host.py` com ABI LADSPA nativa executada em subprocesso descartável para renderização WAV PCM mono de curta duração. Validação de plugin pelo catálogo, saída separada com gravação exclusiva, timeout e limites básicos de recursos. Teste de integração compila plugin LADSPA de ganho e verifica amostras efetivamente processadas, além de falha/timeout sem interromper API ou sobrescrever WAV original. Roteamento PipeWire, faders, Monitor/Stream e bypass da cadeia ativa continuam inalterados: ainda não existe processamento DSP ao vivo.


## v0.9.38.26 — host LADSPA estéreo offline e parâmetros por porta

O host LADSPA foi expandido para WAV mono/estéreo, plugins 2x2 estéreo em uma instância, ou processamento estéreo por dois exemplares isolados de um plugin 1x1 mono. Controles LADSPA podem ser fornecidos por índices numéricos válidos em JSON, mantendo `--gain` como padrão do primeiro controle. Os testes compilam uma biblioteca C estéreo com ganho e deslocamento para verificar que esquerda e direita não se misturam; também verificam fallback dual-mono, mono preexistente e falhas de subprocesso sem alterar arquivo original. Continua estritamente offline, sem alterar PipeWire/OBS ou habilitar DSP ao vivo. Hints LADSPA e defaults específicos dos plugins ainda não estão implementados.
