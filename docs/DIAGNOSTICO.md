# Diagnóstico e solução de problemas

[Início](../README.md) · [Instalação e reversão](INSTALACAO.md) · [Manual](MANUAL-DE-FUNCOES.md)

## Identificar a versão e o estado da sessão

Execute como usuário normal. Os comandos abaixo apenas consultam o estado do áudio.

```bash
cat "$HOME/.local/share/bam-mixer-v0938/VERSION"
systemctl --user is-active bam-mixer-v0938.service
journalctl --user -u bam-mixer-v0938.service -b -n 60 --no-pager
pactl list short sinks | grep -F bam_
pactl list short modules | grep -F module-loopback
pactl list short sink-inputs
wpctl status
```

Espere nove destinos de canal e `bam_stream_master_v1` no pacote 0.9.39. A quantidade de pontes depende dos canais em uso e das associações. Consulte o [histórico](HISTORICO.md) antes de aplicar instruções específicas de outra versão.

## API offline ou erro de socket

A janela consulta `$XDG_RUNTIME_DIR/bam-mixer-v0938/control.sock`. Se o serviço falhou, consulte `systemctl --user status bam-mixer-v0938.service --no-pager -l` e localize o primeiro erro no diário. Se estiver apenas parado e você quiser iniciar o BAM, execute `systemctl --user start bam-mixer-v0938.service`. Evite reinícios sucessivos ou a remoção manual de módulos.

## Chiado ao trocar a saída do Monitor

```bash
journalctl --user -u bam-mixer-v0938.service -b --no-pager | grep -F 'BAM Monitor:' | tail -20
```

| Registro | Interpretação |
| --- | --- |
| `transferência direta confirmada 5` | Cinco pontes do Monitor chegaram ao destino. O número não conta erros. |
| `nova tentativa mon:chat 130 -> 126` | A partir da 0.9.38.31, somente a ponte desviada recebe essa nova tentativa. Os índices mudam entre sessões. |
| `transferência recusada, recuperando` | O movimento falhou ou a confirmação ficou instável. Leia a causa na mesma linha. |
| `criação de pontes` | O controlador iniciou a criação ou recuperação de conexões. A mensagem isolada não comprova chiado. |

Compare a hora exata do ruído com o registro. Observe se ele também chega ao OBS. Uma pausa curta pode ocorrer ao reduzir e restaurar o ganho do Monitor. Caso apareça `mon:chat`, confirme o destino da ponte de Chat. Não fixe números de saída na configuração.

## Chiado ao abrir um aplicativo

Diferencie a primeira reprodução da reabertura. Com o VLC totalmente fechado, compare o atalho normal com **VLC via BAM**, se disponível. Mantenha o mesmo arquivo, volume e saída física.

```bash
journalctl --user -u bam-mixer-v0938.service -b --no-pager | grep -F 'BAM VLC:' | tail -12
pw-top -b -n 10
```

A primeira observação do BAM pode ocorrer depois de outra alteração de rota. Confira se houve movimento posterior. Em `pw-top`, compare a variação de `ERR` durante o evento. Um contador que permanece em 32 não indica 32 erros novos. Taxas de 44,1 e 48 kHz, por si sós, não identificam a causa. Se o EasyEffects estiver ativo, confira o destino dos fluxos com `pw-link -l`.

## Som ausente ou duplicado

- **Monitor** — confira a saída escolhida no BAM, o fone do canal e o volume mestre. O destino do BAM pode diferir do padrão do GNOME.
- **Stream** — confira o envio por canal, o volume do Stream Mix e a fonte `bam_stream_master_v1.monitor` no OBS. Se ouvir eco, verifique se a captura de desktop ou de aplicativo repete o sinal do master.
- **Entradas** — os cartões controlam captura. Ajustar o ganho não cria retorno nos fones. Reabra o painel para atualizar a lista de fontes físicas.
- **Aplicativo ausente** — no pacote 0.9.39, use **+** junto ao nome do canal, limpe a busca e confira as páginas seguintes. O seletor omite aplicativos já associados ao próprio destino.

## Interface e atualização

Se as abas não aparecerem, confira a versão instalada e o atalho usado. Se a instalação for interrompida antes da troca de arquivos, salve a primeira mensagem de erro. Em falha posterior, confira o resultado da recuperação antes de restaurar manualmente.

Ao relatar um problema, informe versão, aba, tamanho da janela, escala do GNOME, dispositivo de origem e destino, horário e passos para reproduzir. Revise nomes de usuário, caminhos pessoais e identificadores de dispositivos antes de publicar logs.

## Referência do checkout 0.9.38.26

Os comandos a seguir pressupõem uma cópia do repositório e devem ser executados a partir da raiz.

### Travamentos no boot

GRUB, Plymouth (três pontos), GDM e login antecedem o autostart XDG. Use `bash tools/diagnosticar-boot.sh` e `systemd-analyze critical-chain`; evitar atribuir congelamentos pré-login diretamente a um aplicativo aberto após a sessão.

### Alta CPU no GNOME

```bash
pid=$(pgrep -u "$USER" -x gnome-shell | head -n 1)
top -b -d 1 -n 5 -p "$pid"
```

Diagnósticos anteriores mostraram sobrecargas temporárias em OpenTabletDriver, navegadores, Ferdium, GNOME e Nautilus, com PipeWire tipicamente leve; não assumir uma causa única sem medições contemporâneas.

### Testes

```bash
python3 -m compileall -q backend ui pool startup tools
python3 -m unittest discover -s tests -v
```
