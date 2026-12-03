#!/usr/bin/env bash
# Read-only system-level and login startup investigation. No root changes.
set -u
printf '=== BAM: inicialização usuário ===\n'
systemctl --user list-unit-files --no-pager | grep -i bam || true
printf '\n=== BAM: serviços ativos agora ===\n'
systemctl --user list-units --all --no-pager | grep -i bam || true
printf '\n=== BAM: unidade atual ===\n'
systemctl --user cat bam-mixer-v0938.service || true
printf '\n=== Entradas XDG autostart BAM ===\n'
grep -Ril -i bam "${XDG_CONFIG_HOME:-$HOME/.config}/autostart" /etc/xdg/autostart 2>/dev/null || true
printf '\n=== Tempo de boot systemd ===\n'
systemd-analyze time || true
printf '\n=== Serviços mais lentos no boot ===\n'
systemd-analyze blame 2>/dev/null | head -n 25 || true
printf '\n=== Avisos e erros da inicialização atual ===\n'
journalctl -b -p warning --no-pager -n 60 || true
printf '\n=== Estado do GDM / interface de login ===\n'
systemctl status display-manager.service --no-pager -l 2>&1 | head -n 35 || true

printf '\n=== Serviços BAM no systemd DE SISTEMA (somente leitura) ===\n'
systemctl list-unit-files --no-pager | grep -i bam || true
printf '\n=== Cadeia crítica do boot ===\n'
systemd-analyze critical-chain --no-pager 2>/dev/null | head -n 40 || true
printf '\n=== Logs do gerenciador de login ===\n'
journalctl -b -u display-manager.service -n 60 --no-pager || true
