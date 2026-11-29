#!/usr/bin/env bash
# BAM Rust alpha: control-plane test on the real PipeWire session.
# No system service, sudo, or replacement of existing Python BAM.
set -euo pipefail
umask 077
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BIN="$ROOT/bin/bam-native-channel-session"
OBSERVER="$ROOT/bin/bam-native-graph"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/bam-rust-alpha-test"
DURATION="${BAM_ALPHA_DURATION:-90}"
VLCA=0
ZENA=0
if (( EUID == 0 )); then echo "ERRO: nunca execute com sudo." >&2; exit 2; fi
for arg in "$@"; do
  case "$arg" in
    --rotear-vlc) VLCA=1 ;;
    --rotear-zen) ZENA=1 ;;
    --sem-roteamento) ;;
    *) echo "Opção desconhecida: $arg (use --rotear-vlc ou --rotear-zen)." >&2; exit 2 ;;
  esac
done
if [[ ! "$DURATION" =~ ^[0-9]+$ ]] || ((DURATION<10 || DURATION>180)); then
  echo "ERRO: BAM_ALPHA_DURATION deve ser de 10 a 180 segundos." >&2
  exit 2
fi
if [[ -n "${PIPEWIRE_RUNTIME_DIR:-}" || -n "${PIPEWIRE_REMOTE:-}" ]]; then
  echo "ERRO: variáveis PipeWire personalizadas detectadas. Use sua sessão padrão." >&2
  exit 2
fi
for command in flock timeout ldd od wpctl; do
  command -v "$command" >/dev/null 2>&1 || {
    echo "ERRO: comando ausente: $command." >&2; exit 3;
  }
done
for binary in "$BIN" "$OBSERVER"; do
  [[ -f "$binary" ]] || { echo "ERRO: binário ausente: $binary" >&2; exit 3; }
  if ldd "$binary" 2>&1 | grep -q 'not found'; then
    echo "ERRO: bibliotecas ausentes para $binary" >&2
    ldd "$binary" >&2
    exit 3
  fi
  chmod u+x "$binary"
done
mkdir -p "$STATE"
chmod 700 "$STATE"
exec 9>"$STATE/alpha.lock"
flock -n 9 || { echo "ERRO: outro teste BAM Rust está ativo." >&2; exit 3; }
RUN="$STATE/run-$(date +%Y%m%d-%H%M%S)-$$"
mkdir -m 700 "$RUN"
hex() { LC_ALL=C od -An -v -tx1 | tr -d ' \n'; }
{
  printf 'BAM-CHANNELS-1\t3\n'
  printf 'C\t1\t%s\n' "$(printf 'Música' | hex)"
  if ((VLCA)); then printf 'A\t1\t%s\n' "$(printf 'vlc' | hex)"; fi
  printf 'C\t2\t%s\n' "$(printf 'Navegador' | hex)"
  if ((ZENA)); then printf 'A\t2\t%s\n' "$(printf 'zen' | hex)"; fi
} > "$RUN/channels-v1.bam"
chmod 600 "$RUN/channels-v1.bam"
wpctl status > "$RUN/wpctl-antes.txt" 2>&1 || true
echo "BAM Rust alpha: controlador e observador nativos."
echo "Pasta de relatórios: $RUN"
echo "Roteamento: VLC=$VLCA / Zen=$ZENA | máximo: $DURATION segundos."
echo "ATENÇÃO: apps encaminhados aos sinks experimentais podem FICAR SEM SOM."
echo "As pontes reais para G435/OBS ainda não estão integradas."
echo "Ctrl+C encerra; o BAM Python instalado não é substituído."
"$OBSERVER" > "$RUN/graph.log" 2>&1 &
OBSERVER_PID=$!
cleanup() {
  kill "$OBSERVER_PID" >/dev/null 2>&1 || true
  wait "$OBSERVER_PID" >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM
set +e
BAM_NATIVE_EXPERIMENTAL_USER_SESSION=I_ACCEPT_TEMPORARY_AUDIO_ROUTING \
  timeout --signal=TERM --kill-after=5s "${DURATION}s" \
  "$BIN" --experimental-user-session --state-dir "$RUN" \
  > "$RUN/controlador.log" 2>&1
status=$?
set -e
wpctl status > "$RUN/wpctl-depois.txt" 2>&1 || true
echo "Controlador encerrou com código $status (124 = prazo atingido)."
echo "Confirmações reais de roteamento:"
grep 'OK native-session-route-confirmed' "$RUN/controlador.log" || true
echo "Relatório completo: $RUN"
echo "Se VLC/Zen ficar sem som: reinicie a reprodução e selecione G435."
if [[ "$status" != 124 && "$status" != 0 && "$status" != 143 && "$status" != 130 ]]; then
  echo "Falha no controlador:" >&2
  tail -n 15 "$RUN/controlador.log" >&2
  exit "$status"
fi
