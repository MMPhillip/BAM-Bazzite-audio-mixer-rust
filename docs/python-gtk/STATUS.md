# BAM — Estado da integração Python/GTK (30/11/2026)

## Status real, sem confundir os produtos

| Componente | Estado | Evidência / limite |
|---|---|---|
| Mixer Python/GTK v0.9.24 (base funcional v0.9.23) | Validado manualmente no Bazzite em 30/11/2026 | Usuário confirmou que a v0.9.24 "funcionou sem problemas"; não significa homologação em outras máquinas. |
| Medidores de áudio v0.9.22+ | Validados manualmente | Usuário confirmou "tá ótimo" após correção de leitura contínua e baixa latência. |
| Drag & Drop de aplicativos | Validado manualmente | Confirmado funcional na v0.9.17; preservado na v0.9.24. |
| Transferência efetiva de aplicativo entre canais | Funcional; latência remanescente | Melhorou na v0.9.21; não é instantânea no Bazzite. |
| Criação de canal vazio v0.9.23 | Sem chiado na operação de cadastro | Canais são criados inicialmente desativados; ativação pode ser uma operação distinta e ainda não foi validada quanto ao ruído. |
| Núcleo Rust alpha.20 neste repositório | Experimental | Não possui paridade com o aplicativo Python/GTK e não deve substituir a instalação existente. |

**Importante:** o código completo de v0.9.23 Python/GTK ainda não foi transferido para o GitHub por este commit. A documentação e o patch isolado estão versionados aqui; isto **não** é uma publicação de fontes completas nem um lançamento do aplicativo. O arquivo de distribuição identificado para conferência é `bam-original-v0.9.23-cadastro-sem-chiado.zip`, com SHA-256 `c553299c1fc08291e0c180bf9517aa2e75110ccc40a3cfa0547add298e7a21f6`. Não existe link de distribuição público verificado no GitHub.

## Arquitetura em produção experimental

O componente Python/GTK usa GTK (GNOME/Wayland), API de controle Python, gerenciador de canais e um motor de roteamento sobre PipeWire/pipewire-pulse. Os cartões possuem nomes independentes dos aplicativos associados; ícones discretos identificam os aplicativos; os canais contêm controles independentes de Monitor e Stream; o Stream pode ser capturado pelo OBS. Os faders devem refletir alterações durante o arraste, sem modificar indevidamente o volume original dos aplicativos. A captura dos medidores é passiva e solicita baixa latência (buffers de 30 ms, processamento em blocos de 10 ms), sem tocar no grafo de áudio.

Uma instalação funcional pode usar um núcleo Rust separado, mas isto não significa que o protótipo Rust alpha.20 neste repositório implemente todo o mixer.

## Dispositivo e plataforma dos testes manuais

Bazzite, GNOME/Wayland, PipeWire e pipewire-pulse. Cenários com navegador Zen, VLC, OBS, headset Logitech G435 e microfone Fifine. Não generalizar essa validação para outras distribuições, outras versões do GTK ou outras placas de som.

## Conhecidos / para lançamento

- A associação e a alteração de rota são separadas; a movimentação pode ser perceptivelmente mais lenta que a UI. A v0.9.21 melhorou, mas ainda não alcançou imediatismo comprovado.
- Ao habilitar um canal recém-criado, o motor pode alterar o grafo de áudio; não afirmar que essa operação está livre de chiado sem ensaio.
- Testes Python automatizados não simulam GNOME/Wayland e um servidor PipeWire real.
- Falta empacotamento final, integração do código completo Python/GTK no repositório, verificação de restauração e validação de estabilidade prolongada.
- Nunca reiniciar serviços de áudio durante uma gravação/transmissão sem avisar.

## 30/11/2026 — v0.9.24 validada manualmente

Foi preparado um pacote de **diagnóstico/QA**, sem modificações no motor ou na UI da v0.9.23. O usuário testou v0.9.24 no Bazzite e confirmou que **funcionou sem problemas**. Não houve relato de execução do diagnóstico completo nem medições de estabilidade prolongada: isso permanece pendente. Ver [roteiro de QA v0.9.24](QA-v0.9.24.md).

## Próximo pacote de teste: v0.9.25 (não validado no Bazzite)

Foco na qualidade da distribuição: pré-checagem `instalar-ui.sh --check`, verificação pós-instalação `--verify` e verificações de integridade SHA-256. Os arquivos funcionais de UI, backend, motor e roteamento permanecem byte a byte idênticos à v0.9.24. O novo ZIP ainda não foi testado pelo usuário e não é lançamento oficial. Ver [QA v0.9.25](QA-v0.9.25.md).
