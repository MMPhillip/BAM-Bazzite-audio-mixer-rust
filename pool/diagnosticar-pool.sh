#!/usr/bin/env bash
# Read-only diagnostic; does NOT create, unload or restart anything.
set -u
cd "$(dirname "$0")" || exit 1
echo 'BAM — diagnóstico do pool declarativo (somente leitura)'
python3 instalar-pool.py --verify
verificacao=$?
echo
echo '=== Módulos null-sink BAM carregados ==='
if command -v pactl >/dev/null 2>&1; then
  pactl list short modules 2>&1 | grep -E 'module-null-sink.*sink_name=bam_' || true
fi
echo
echo '=== Memória do sistema ==='
free -h 2>&1 || true
echo
echo '=== Processos com maior consumo de RAM (RSS KiB) ==='
ps -eo pid,comm,rss,%cpu --sort=-rss 2>&1 | head -n 14 || true
echo
echo '=== Serviços PipeWire e WirePlumber ==='
systemctl --user is-active pipewire.service pipewire-pulse.service wireplumber.service 2>&1 || true
echo
echo '=== Estado do teste ==='
if [[ "$verificacao" -eq 0 ]]; then
    echo '9/9 saídas verificadas; confirme que a saída física continua padrão.'
else
    echo 'Pool incompleto ou serviços BAM indevidamente ativos; não reative legados.'
fi
echo 'Não faz alterações no sistema.'
