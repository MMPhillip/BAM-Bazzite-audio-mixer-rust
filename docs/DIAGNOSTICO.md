# Diagnóstico e solução de problemas

## API OFFLINE / erro `[Errno 2]`

A UI não encontrou o socket em `$XDG_RUNTIME_DIR/bam-mixer-v0938/control.sock`; não significa necessariamente que o PipeWire esteja indisponível. Consultar:

```bash
systemctl --user status bam-mixer-v0938.service --no-pager -l
journalctl --user -u bam-mixer-v0938.service -n 60 --no-pager -l
```

Evite dar `reset-failed` e `start` repetidamente sem identificar erro de inicialização.

## Sem som apesar de GNOME tocar no headset

O GNOME utiliza a saída física diretamente; o BAM depende de uma ponte `bam_*.monitor -> dispositivo físico`. Primeiro verificar saída selecionada:

```bash
python3 tools/saida-bam.py --list
python3 tools/saida-bam.py --auto
python3 tools/diagnosticar-rota.py
```

Confirmar se há fluxos nos canais virtuais e pontes diretas ativas. Se a interface estiver offline, iniciar API uma vez, obter registros, não reiniciar PipeWire indiscriminadamente.

## Estalos/chiado ao transferir

A v0.9.38.4 removeu a dupla ponte Monitor; não reintroduzir barramentos intermediários. Verificar chamadas de roteamento e tempo de publicação dos fluxos antes de adicionar novos fades.

## Travamentos no boot

GRUB, Plymouth (três pontos), GDM e login antecedem o autostart XDG. Use `bash tools/diagnosticar-boot.sh` e `systemd-analyze critical-chain`; evitar atribuir congelamentos pré-login diretamente a um aplicativo aberto após a sessão.

## Alta CPU no GNOME

```bash
pid=$(pgrep -u "$USER" -x gnome-shell | head -n 1)
top -b -d 1 -n 5 -p "$pid"
```

Diagnósticos anteriores mostraram sobrecargas temporárias em OpenTabletDriver, navegadores, Ferdium, GNOME e Nautilus, com PipeWire tipicamente leve; não assumir uma causa única sem medições contemporâneas.

## Testes

```bash
python3 -m compileall -q backend ui pool startup tools
python3 -m unittest discover -s tests -v
```
