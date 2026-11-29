#!/usr/bin/env bash
# BAM GTK4 Rust — approved GNOME layout, UI-only preview.
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BIN="$ROOT/bin/bam-gtk"
if (( EUID == 0 )); then
  echo "ERRO: não execute como root ou com sudo." >&2
  exit 2
fi
if [[ ! -f "$BIN" ]]; then
  echo "ERRO: bam-gtk não está no pacote. Extraia o ZIP inteiro." >&2
  exit 2
fi
if [[ -z "${WAYLAND_DISPLAY:-}" && -z "${DISPLAY:-}" ]]; then
  echo "ERRO: execute dentro da sessão gráfica GNOME." >&2
  exit 2
fi
chmod u+x "$BIN"
if command -v ldd >/dev/null 2>&1 && ldd "$BIN" 2>&1 | grep -q 'not found'; then
  echo "ERRO: bibliotecas GTK4 do sistema não encontradas:" >&2
  ldd "$BIN" >&2
  exit 3
fi
echo "BAM GTK4 Rust — teste visual e de interação."
echo "A interface respeita o layout GNOME previamente aprovado."
echo "Os controles de ganho ainda NÃO modificam o áudio."
echo "Não altera nem encerra o BAM instalado."
echo "Preferências: ~/.local/state/bam-rust-gtk-alpha/"
exec "$BIN"
