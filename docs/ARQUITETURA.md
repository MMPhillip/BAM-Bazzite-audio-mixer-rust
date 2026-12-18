# Arquitetura do BAM

[Início](../README.md) · [Manual de funções](MANUAL-DE-FUNCOES.md)

Este guia descreve o pacote 0.9.39. A [versão do código no GitHub](../VERSION.txt) ainda é 0.9.38.26. Os caminhos `app/` pertencem ao ZIP. A comparação dos diretórios `app/backend/` das versões 0.9.38.31 e 0.9.39 encontrou somente a alteração da constante `VERSION`.

## Caminho do áudio

```mermaid
flowchart LR
    A[Aplicativos] --> B[Canal virtual]
    B --> C[Ponte Monitor]
    B --> D[Ponte Stream]
    C --> E[Saída física]
    D --> F[Stream Master]
    F --> G[Captura no OBS]
```

Cada canal tem um identificador de destino estável. Alterar o nome visível preserva o destino. O controlador verifica os nove destinos `bam_browser`, `bam_music`, `bam_system`, `bam_game`, `bam_chat` e `bam_aux_1` a `bam_aux_4`. Recupera os que faltam quando possível. O destino de exportação `bam_stream_master_v1` fica separado.

As duas pontes de cada canal usam `module-loopback`. Cada ganho efetivo combina volume do canal e volume mestre da respectiva mistura. O envio Stream pode ser desligado separadamente. A captura do OBS usa `bam_stream_master_v1.monitor`. O Monitor é direto, sem barramento intermediário.

## Quando um aplicativo começa a tocar

1. O controlador identifica o fluxo e consulta o proprietário da associação. Mantém as pontes de canais habilitados com apps associados preparadas mesmo durante silêncio. As demais pontes ociosas podem ser liberadas após 45 segundos.
2. Confere a propriedade dos módulos e o destino real do fluxo. Uma mudança manual externa é respeitada, com uma tentativa limitada de recuperação em caso de interceptação pelo EasyEffects.
3. Se o fluxo precisa mudar, a transferência protegida reduz o ganho e restaura os níveis por canal de áudio. O atalho opcional do VLC solicita o destino via `PULSE_SINK` antes da reprodução quando as duas pontes estão disponíveis.

Manter pontes prontas pode manter o dispositivo ativo e elevar o consumo em repouso. O intervalo de 45 segundos deixou de ser a explicação suficiente para o chiado após a experiência com a 0.9.38.28.

## Troca do Monitor desde 0.9.38.31

O modo automático acompanha a saída padrão elegível. O modo manual conserva a preferência em caso de desconexão temporária.

- O controlador identifica cada ponte por módulo, argumentos e fluxo. Registra o destino original do módulo separadamente do destino ao vivo.
- Reduz o volume das pontes Monitor, move os fluxos e exige duas leituras consecutivas com todo o conjunto no destino. Uma ponte ainda desviada pode receber uma nova tentativa individual.
- Restaura o ganho de acordo com o canal e o mestre. Se a transferência falhar, tenta desfazer os movimentos parciais e recorre à recriação das pontes Monitor.
- As pontes Stream e o volume físico global ficam fora dessa operação. Pode haver uma breve pausa de escuta.

## Componentes e estado

| Componente | Responsabilidade |
| --- | --- |
| `app/backend/core.py` | Pontes, volumes, recuperação, Monitor e Stream |
| `app/backend/manager.py` | Perfis, inventário, associação única de cada aplicativo e até oito apps por canal |
| `app/backend/server.py` | API JSON por socket UNIX do usuário, sem porta de rede |
| `app/ui/bam_ui.py` e `layout.py` | Cartões e tabela com controles reutilizados, distribuição por espaço disponível e paginação |
| `app/ui/bam_output_devices.py` | Seleção explícita de dispositivos e volume de captura |
| `app/ui/bam_meters.py` e `bam_microphone_meter.py` | Leitura passiva de picos em memória |
| `instalar.py` do ZIP | Verificações, troca da instalação e recuperação |

A API usa `$XDG_RUNTIME_DIR/bam-mixer-v0938/control.sock` e o manifesto de propriedade fica em `owned.json` no mesmo diretório. Esses arquivos são temporários. Nunca reutilize IDs de módulos de outra sessão para remover pontes.

Por padrão, `~/.config/bam-mixer-v0938/` contém `channels.json`, `audio.json` e `appearance.json`. A aba, a ordem, os vínculos e suas proporções ficam em `~/.config/bam-rust/ui-settings.json`. O nome histórico desse diretório não implica execução de um serviço Rust.

## Plugins e processamento offline

O checkout 0.9.38.26 contém o catálogo e o host LADSPA descritos a seguir. O ZIP 0.9.39 conserva pastas locais de plugins e presets na atualização, mas não inclui esses módulos de desenvolvimento nem uma cadeia de efeitos em tempo real.


A arquitetura futura terá: catálogo de plugins Linux, configuração persistente de cadeias por canal, host DSP **separado da GTK** e adaptador de áudio com bypass e recuperação de falhas, evitando interferir na rota Monitor/Stream. A fundação atual está em `backend/plugins.py`, com API e CLI; executa somente leitura de diretórios e gravação de JSON, **sem carregar bibliotecas nativas nem módulos PipeWire**. Um único diretório de pesquisa escolhido pelo usuário, inclusive subpastas, sem varredura global. LV2/LADSPA são a primeira prioridade de execução; CLAP/VST3 Linux catalogados para integração posterior. Plugins Windows, Wine, Yabridge e Carla excluídos. Presets e cadeias são dados de configuração, não sinal de DSP ativo.


## v0.9.38.25 — host LADSPA offline separado

O módulo `backend/ladspa_host.py` executa a ABI LADSPA (descriptor, instantiate, connect_port, run, cleanup) apenas dentro de subprocesso, com limites para CPU/memória, renderizando arquivos WAV curtos. A API e a UI não importam nem carregam bibliotecas de plugins. Entrada e saída não se sobrepõem; falhas não substituem arquivos do usuário. A configuração de cadeia permanece em bypass e nenhuma porta PipeWire é alterada. Teste com módulo LADSPA real compilado em CI demonstra mudança das amostras; este host ainda não é engine de áudio em tempo real nem sandbox de segurança. O suporte estéreo e os parâmetros por índice chegaram na revisão seguinte.


## v0.9.38.26 — estéreo nativo ou dual-mono

O subprocesso `ladspa_host.py` suporta 1 ou 2 canais PCM, usando os índices de porta LADSPA da biblioteca. Plugins 2x2 operam em uma única instância com as duas entradas/saídas conectadas; plugins 1x1 operam em instâncias independentes para esquerda e direita, evitando crossfeed inadvertido. Os parâmetros de entrada são passados como valores numéricos por porta após validação, mas ainda não interpretam as pistas de escala do descritor. Continua offline sem acesso aos módulos PipeWire nem alteração dos perfis BAM.
