# BAM v0.9.24 — pacote de estabilização (ainda não validado no Bazzite)

Esta versão **não altera a UI, o engine, o Control API, o backend de roteamento nem os instaladores** da v0.9.23. Acrescenta diagnóstico de estabilidade apenas de leitura, testes unitários e documentação.

## Como testar com o pacote v0.9.24

```bash
bash ./testar-ui.sh
bash ./diagnosticar-estabilidade.sh --segundos 20 --intervalo 1
bash ./diagnosticar-estabilidade.sh --segundos 20 --json
/usr/bin/python3 -m unittest discover -s tests -p 'test_*.py' -q
```

A ferramenta lê apenas `/proc` e utiliza consultas `pactl list short`; não captura PCM, não modifica volumes ou rotas, não carrega módulos e não reinicia serviços. Mostra pico de CPU por processo, memória residente e mudança nas **contagens** de sinks, sink-inputs e módulos. Contagens não medem latência real e não provam ausência de chiado.

Teste automatizado local realizado no pacote: **133 testes, 128 aprovados, 5 ignorados**. Execução exploratória em ambiente isolado de container foi bem-sucedida (sem processo BAM ou servidor Pulse). O usuário ainda não testou este pacote no GNOME/Bazzite.

- Arquivo: `bam-original-v0.9.24-estabilizacao-e-diagnostico.zip`
- SHA-256: `c145ee25fa99242cb8ce7d8bb602cac12c72f6428858c8b0622bc63f9f1583be`
- **Distribuição:** ZIP gerado na sessão de desenvolvimento, ainda não publicado como release do GitHub; não criar links externos inexistentes.
- **Próximo passo:** coleta com playback Zen/VLC e OBS Stream, relatório de CPU/RAM, confirmação de ausência de regressões e controle sobre mudança do grafo na ativação.

**Risco importante:** o núcleo Rust experimental alpha.20 não é o mixer Python/GTK v0.9.24. Não substituir o mixer Python pelo Rust.
