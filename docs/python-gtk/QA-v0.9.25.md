# BAM v0.9.25 — pacote de instalação verificável (QA; sem validação no Bazzite)

**Data:** 30/11/2026. Base funcional: v0.9.24, validada pelo usuário. A v0.9.25 NÃO altera aplicação GTK, motor, API, roteamento, DnD, faders ou medidores. A versão da UI na janela continua 0.9.23.

## Mudanças

- `instalar-ui.sh --check`: pré-checagem somente leitura (arquivos Python e destinos), sem tocar no perfil do usuário ou nos serviços.
- `instalar-ui.sh --verify`: compara os 10 arquivos de UI instalados e os lançadores com os do pacote; apenas leitura.
- `verificar-pacote.py`: valida `SHA256SUMS.txt` de 62 arquivos de distribuição, para detectar corrupção acidental da extração; não oferece assinatura digital nem comprovação de procedência.
- `BASELINE-v0.9.24.sha256`: hashes de 32 arquivos funcionais para impedir alterações inadvertidas de UI/motor/referências do backend.
- Novos testes com HOME temporária isolam instalação e verificação, sem PipeWire.

## Comandos sugeridos

```bash
python3 verificar-pacote.py
bash ./instalar-ui.sh --check
bash ./testar-ui.sh
# Instalação opcional SOMENTE da interface, após aprovação manual:
bash ./instalar-ui.sh
bash ./instalar-ui.sh --verify
# Reversão somente da interface:
bash ./instalar-ui.sh --rollback
```

Executar sem sudo. A instalação e a reversão **não alteram motor/API/canais nem dispositivos de áudio**. Para instalação anterior inexistente, `--uninstall` em vez de `--rollback`.

## Evidência e limites

- Testes automatizados locais: **137 executados, 132 aprovados, 5 ignorados**.
- ZIP extraído e verificado em ambiente isolado: manifesto SHA-256 confere.
- **Não testado ainda em uma sessão real Bazzite/GNOME/Wayland**.
- Distribuição temporária na sessão de desenvolvimento, **não publicada como release GitHub**: `bam-original-v0.9.25-instalacao-verificavel.zip`.
- SHA-256 do ZIP: `68e52bc887f696888e0e5fae2017f17553d2404483e900dc372c1e1633bcd25b`.
- Código completo Python/GTK ainda não foi importado para este repositório; os arquivos Rust alpha.20 aqui existentes são outra trilha experimental. Não divulgar o repositório como distribuição executável de v0.9.25.

Próxima fase após validação manual: empacotamento de distribuição e refinamentos pontuais, preservando a base estável.
