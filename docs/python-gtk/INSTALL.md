# Operação e reversão — BAM v0.9.23 (Python/GTK)

**Escopo:** estas instruções aplicam-se **ao pacote original v0.9.23 já obtido e verificado**, não ao repositório Rust isoladamente. O código Python completo ainda não foi importado para este repositório.

Verifique o ZIP pelo hash SHA-256:

```bash
sha256sum bam-original-v0.9.23-cadastro-sem-chiado.zip
# c553299c1fc08291e0c180bf9517aa2e75110ccc40a3cfa0547add298e7a21f6
```

Em uma sessão GNOME/Wayland do usuário (sem sudo e fora de transmissão/gravação), extraia o ZIP e entre na pasta `bam-original-v0.9.23`.

```bash
/usr/bin/python3 backend/install_safe_create.py --check
/usr/bin/python3 backend/install_safe_create.py --apply
bash ./testar-ui.sh
```

O instalador da v0.9.23 exige hash conhecido do `manager.py` anterior; caso não corresponda, **aborta sem alterações**. Ele substitui **somente `~/.local/share/bam-rust/channel-manager/manager.py`**, faz backup em `~/.local/share/bam-rust/safe-create-backups/` e reinicia apenas a API de controle identificada. Não reinicia o motor de áudio; não modifica canais existentes.

**Não executar** `backend/install_engine.py` para aplicar somente essa correção.

Reversão (preserva configuração, nomes, rotas e volumes):

```bash
/usr/bin/python3 backend/install_safe_create.py --rollback
```

Teste manual: tocar no VLC/Zen, criar canal, observar ausência de ruído, verificar que novo canal está desativado, ativá-lo separadamente pelo menu, testar transferência de aplicativo, medidores e faders Monitor/Stream.

Diagnóstico do pacote: `./diagnosticar-medidores.sh --segundos 8` e `./diagnosticar-transferencia.sh zen` não devem modificar rotas. Evite usar comandos de instalação durante lives.
