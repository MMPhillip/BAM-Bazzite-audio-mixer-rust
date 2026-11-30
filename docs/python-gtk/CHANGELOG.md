# Histórico de desenvolvimento do mixer Python/GTK BAM

Validações indicadas abaixo são relatos de testes manuais no Bazzite; o GitHub ainda não contém os fontes completos dessa linha.

- **v0.9.16:** base de referência para interface, arraste e medidores.
- **v0.9.17:** reparada a prioridade de gestos entre cartão e ícone de aplicativo; Drag & Drop de aplicativos confirmado funcionando.
- **v0.9.18:** captura de áudio dos medidores com recuperação e leitura contínua; corrigida disputa de capturas alternativas.
- **v0.9.19:** diagnóstico e reparo da transferência de fluxos remanescentes em canal anterior, com verificações de proprietário.
- **v0.9.20:** transferência para canal desativado exige ativação explícita; usuário confirmou que a transferência passou a funcionar.
- **v0.9.21:** motor passa a reagir a alterações da configuração sem depender somente do ciclo periódico; tempo de transferência melhorou, mas não ficou instantâneo.
- **v0.9.22:** medidores com captura passiva solicitando baixa latência (30 ms / 10 ms) e sem retenção artificial de pico antigo; usuário aprovou a responsividade.
- **v0.9.23:** `create_output` registra canais vazios como `enabled: false` e não abre sink/pontes até ativação explícita; usuário confirmou que o chiado ao criar canais desapareceu. A alteração isolada está em [patch de criação segura](../../patches/v0.9.23-safe-create.patch).

### v0.9.23: testes e limitações

`python3 -m unittest discover -s tests -p 'test_*.py' -q`: **126 testes executados, 121 aprovados, 5 ignorados** na árvore local do ZIP. Teste automatizado não comprova ruído, atraso ou responsividade do GNOME/PipeWire real.

A operação de cadastro de canal está validada sem chiado; a ativação é uma operação distinta, com possíveis alterações na topologia de áudio.

### Princípios de preservação

Não reescrever um subsistema que já foi validado para ajustar outro. Monitor e Stream devem permanecer independentes, Drag & Drop de cartões e aplicativos continua ativo, nomes personalizados não podem depender do aplicativo, e medidores precisam refletir o áudio realmente capturado. Não substituir o núcleo Python funcional pelo protótipo Rust alpha.20.

- **v0.9.24 (QA; aguardando validação manual):** diagnóstico não invasivo de processos e contagens PipeWire/Pulse, mais sete testes automatizados; sem alterações na interface ou na arquitetura de áudio da v0.9.23.
