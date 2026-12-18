# BAM — Bazzite Audio Mixer

O BAM permite ouvir um aplicativo nos fones e escolher quanto dele chega ao OBS. Por exemplo, deixe o navegador só no Monitor, envie a música em volume baixo à transmissão e mantenha o chat nos dois destinos. A interface usa Python e GTK 4 sobre PipeWire no Bazzite GNOME.

## Instalar a versão 0.9.39

Baixe o [código da branch main](https://github.com/MMPhillip/BAM-Bazzite-audio-mixer-rust/archive/refs/heads/main.zip) e extraia o ZIP. Feche a janela do BAM e abra um terminal na pasta que contém `instalar.sh`. Na sessão gráfica do GNOME, use sua conta normal.

```bash
bash instalar.sh --verificar
bash instalar.sh
```

O instalador atende a instalações novas, atualizações da 0.9.38.25 até a 0.9.38.31 e reinstalações da 0.9.39. Consulte [pré-requisitos e restauração](docs/INSTALACAO.md). A troca pode interromper o áudio brevemente.

A [versão integrada](VERSION.txt) reúne a interface 0.9.39, a correção do Monitor validada na 0.9.38.31 e os recursos de desenvolvimento de plugins da 0.9.38.26. O catálogo, os presets e o host LADSPA offline acompanham a instalação pelo GitHub. O processamento de efeitos em tempo real continua em desenvolvimento.

Para identificar a instalação local, execute na sessão do usuário

```bash
cat "$HOME/.local/share/bam-mixer-v0938/VERSION"
systemctl --user is-active bam-mixer-v0938.service
```

## Como montar uma mistura

1. Abra o **BAM Mixer**. Na 0.9.39, escolha **Cartões** para usar controles verticais ou **Roteamento** para comparar os canais em linhas.
2. Use **+** ao lado do nome do canal para associar um aplicativo. O menu do canal permite mudar nome, cor, posição e saída virtual.
3. Ajuste **Monitor** para a escuta local e **Stream** para a transmissão. Use a corrente para vincular os volumes proporcionalmente.
4. Escolha a saída física em **Monitor Mix**. No OBS, capture o monitor de `bam_stream_master_v1`. Confira se outra fonte já captura o mesmo som.

Os nove canais incluem Navegador, Música, Sistema, Jogo, Chat e quatro auxiliares. Os nomes são editáveis. Cada canal aceita até oito associações. O painel **Entradas** da 0.9.39 ajusta o ganho de captura sem acrescentar uma saída à mistura.

## Documentação

| Preciso de… | Guia |
| --- | --- |
| Instalar, atualizar ou voltar à versão anterior | [Instalação e recuperação](docs/INSTALACAO.md) |
| Usar as abas, associar aplicativos e controlar microfones | [Manual de funções](docs/MANUAL-DE-FUNCOES.md) |
| Investigar falta de áudio, chiado ou falha de conexão | [Diagnóstico](docs/DIAGNOSTICO.md) |
| Entender as pontes, a API e os medidores | [Arquitetura](docs/ARQUITETURA.md) |
| Consultar versões, decisões e limites de validação | [Histórico](docs/HISTORICO.md) |

## Desenvolvimento

O protótipo Rust está em [archive/legacy-rust-2026-11](https://github.com/MMPhillip/BAM-Bazzite-audio-mixer-rust/tree/archive/legacy-rust-2026-11). O nome do repositório reflete essa origem. A linha atual usa o controlador Python. As [notas técnicas até 0.9.38.26](https://github.com/MMPhillip/BAM-Bazzite-audio-mixer-rust/blob/ce60a19e1ea5ca66440c6e6b917ba0be72d1c525/README.md) preservam os procedimentos anteriores e os exemplos LADSPA.

Na raiz desta árvore, execute os testes sem iniciar o servidor de áudio

```bash
python3 -m compileall -q backend ui pool startup tools
python3 -m unittest discover -s tests -v
```

Ao contribuir, mantenha o roteamento independente de marcas e aplicativos. Registre a versão, o ambiente, o resultado esperado e o observado. Separe resultados simulados de escuta em hardware real.
