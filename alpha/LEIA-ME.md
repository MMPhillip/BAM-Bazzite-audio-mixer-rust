# BAM Rust — pacote integral Alpha para Bazzite

**Pacote experimental com todo o projeto Rust na revisão compilada**, incluindo todos os executáveis da crate e o código-fonte integral. Ele NÃO é ainda a substituição completa do BAM Python instalado.

## Aplicação gráfica GTK4 Rust — teste principal da próxima versão

A nova versão inclui o executável **bam-gtk** e o script **iniciar-interface.sh**.
É a transposição visual do BAM Wave Link Classic/GNOME que já havíamos
aprovado (não um redesign), incluindo cartões nomeados, ícones pequenos,
faders duplos, vínculo proporcional, Stream, masters e workspace centralizado.

Abra a aplicação gráfica diretamente:

```bash
bash ./iniciar-interface.sh
```

Você poderá criar e renomear canais, associar/desvincular aplicativos e testar
redimensionamento, sliders, botões e persistência, em um estado próprio.
**A interface ainda NÃO envia faders ao motor de áudio nem mede PCM.**
Os níveis aparecem indisponíveis em vez de mostrarem valores simulados.
O teste de roteamento do motor Rust permanece separado pelo
`iniciar-alpha.sh`. Seu BAM instalado não será substituído.

Consulte **GUI-TESTE.md** para o roteiro de UX. Depois de validar a interface,
integraremos a UI ao serviço Rust sem mudar o design aprovado.

## Funcionalidades incluídas

- Registro de canais Rust, nomes escolhidos livremente e identidade persistente dos aplicativos.
- Controlador Rust que cria saídas virtuais reais no PipeWire e reconcilia roteamento após reinício de fluxos.
- Observador de nós e links de áudio em Rust.
- Gerenciamento e persistência de canais; mecanismos de volume Monitor/Stream e metering PCM implementados como módulos e testes.
- Todos os outros executáveis Rust da branch, testes e fontes compiláveis em source/.

**Limitações reais:** ainda não existe a interface GTK4 Rust definitiva. O processamento nativo dual bus (Monitor/Stream), seus faders, medidores conectados ao áudio real e pontes para OBS e G435 **não estão integrados ao controlador**. Por isso, aplicativos enviados a saídas experimentais poderão ficar temporariamente sem som.

## Arquivos

- bin/: todos os binários Rust produzidos com cargo build --release --all-features --bins
- source/: árvore integral do repositório de desenvolvimento da revisão
- iniciar-alpha.sh: inicia controlador e observador no PipeWire real sem instalar serviços
- VERSAO.txt: commit SHA e instruções de compilação
- LEIA-ME.md: este guia

## Testar no Bazzite real

Baixe a pasta ZIP do artefato **bam-rust-alpha-full-linux-x86_64** na execução bem-sucedida do workflow **BAM Rust Full Alpha Bundle**, na aba Actions do GitHub. Entre na pasta extraída do pacote no terminal.

Primeiro, para criar e observar canais sem mover aplicativos:

    bash ./iniciar-alpha.sh

Para testar o roteamento real do VLC (o áudio do VLC pode ficar silencioso durante o teste):

    bash ./iniciar-alpha.sh --rotear-vlc

Para incluir Zen:

    bash ./iniciar-alpha.sh --rotear-vlc --rotear-zen

A execução padrão termina em 90 segundos; você também pode usar Ctrl+C. Durante o teste, inicie ou troque uma mídia no VLC. A saída mostrará o caminho da pasta com arquivos controlador.log, graph.log, wpctl-antes.txt e wpctl-depois.txt.

Para ampliar a duração até 150 segundos:

    BAM_ALPHA_DURATION=150 bash ./iniciar-alpha.sh --rotear-vlc

Não utilize sudo. Não é necessário instalar Cargo, Python, rpm-ostree ou serviço novo. Os binários compilados no GitHub Actions são para Linux x86_64; o funcionamento depende das bibliotecas PipeWire disponíveis no sistema.

## Riscos, encerramento e reversão

Com --rotear-vlc ou --rotear-zen, o controlador altera temporariamente o destino dos fluxos desses aplicativos na sessão PipeWire real. Como as pontes Monitor e Stream ainda não estão integradas, esses aplicativos podem ficar sem áudio. O BAM Python existente não é desinstalado ou alterado, mas isso não garante que o áudio de todos os aplicativos fique intocado durante o teste.

Ao encerrar o controlador, as saídas virtuais pertencentes a ele são removidas. O WirePlumber pode manter seleção anterior do destino do fluxo: reinicie a reprodução no VLC/Zen e selecione o headset Logitech G435 no GNOME ou no BAM antigo, se for necessário.

Os logs ficam em ~/.local/state/bam-rust-alpha-test. Para reverter, encerre o teste, remova a pasta do pacote e, opcionalmente, os relatórios. Nenhum serviço systemd é criado.

**Compartilhamento:** logs podem conter nomes de aplicativos e dispositivos. Revise o conteúdo antes de enviar.

## Testes realizados

O GitHub Actions executa testes da crate Rust, testes nativos de PipeWire e WirePlumber em ambiente isolado e empacotamento de todos os binários. O teste de integração anterior validou persistência, criação de saídas, roteamento real entre canais e reconexão de fluxos; isso NÃO equivale a testes de OBS/Monitor/Stream em hardware real.

O código-fonte completo fica dentro do pacote para análise, reprodução dos testes e correções.
