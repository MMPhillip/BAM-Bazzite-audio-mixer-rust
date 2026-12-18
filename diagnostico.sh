#!/usr/bin/env bash
set -eu
umask 077
log=$(mktemp "$HOME/bam-ativacao-XXXXXX.txt")
export LC_ALL=C
echo "Relatório: $log"
echo "Aguarde 3 segundos e abra o aplicativo com o volume baixo. Captura de 20 segundos."
{
date -Is
cat "$HOME/.local/share/bam-mixer-v0938/VERSION"
pactl list short sinks
pactl list short modules | grep module-loopback || true
timeout 21s stdbuf -oL pactl subscribe | awk '/ on sink-input | on module / {print strftime("%T"),$0;fflush()}' &
watcher=$!
pw-top -b -n 20 | awk '$1=="R" {print strftime("%T"),$0;fflush()}'
wait "$watcher" || true
pactl list short sink-inputs
pactl list short modules | grep module-loopback || true
journalctl --user -u bam-mixer-v0938.service --since "1 minute ago" -n 35 --no-pager
} >"$log" 2>&1
echo "Concluído: $log"
