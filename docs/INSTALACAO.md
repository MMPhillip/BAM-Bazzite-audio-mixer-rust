# Instalação e recuperação

[Início](../README.md) · [Diagnóstico](DIAGNOSTICO.md)

| Material disponível | Procedimento |
| --- | --- |
| GitHub com `VERSION.txt` igual a `0.9.39` | Use `bash instalar.sh` na raiz do código extraído. |
| `BAM-0.9.39.zip` com `instalar.sh` e `app/VERSION` | Siga a seção abaixo. |
| Checkout com `VERSION.txt` igual a `0.9.38.26` | Consulte os [procedimentos da árvore 0.9.38](#ferramentas-da-arvore-0938). |
| Instalação anterior a 0.9.38.25 | Preserve seus perfis. A migração direta pelo ZIP 0.9.39 não cobre essa origem. |

## Pacote 0.9.39

O [ZIP do GitHub](https://github.com/MMPhillip/BAM-Bazzite-audio-mixer-rust/archive/refs/heads/main.zip) contém os diretórios `backend/` e `ui/` na raiz e inclui os módulos de plugins. O ZIP original usa a subpasta `app/`. Ambos usam os mesmos comandos de instalação. Para incluir os módulos offline em uma instalação 0.9.39 do ZIP original, reinstale pela cópia do GitHub. A instalação aceita um sistema novo, as versões 0.9.38.25 até 0.9.38.31 e a reinstalação da própria 0.9.39.

**Antes de começar**, encerre gravações e transmissões e feche a janela do BAM. A atualização pode interromper o áudio por alguns instantes. Use uma sessão gráfica do GNOME com sua conta normal, sem `sudo`. O instalador usa Python 3, PyGObject, GTK 4, Cairo, systemd de usuário, PipeWire com compatibilidade PulseAudio, `pactl` e `parec` ou `pacat`.

Se tiver o ZIP original, confira `sha256sum BAM-0.9.39.zip` antes de extrair. O valor abaixo vale exclusivamente para esse arquivo original. Para o código extraído do GitHub, use `sha256sum -c SHA256SUMS`.

```text
67284762ff363ae443da0203001a0d72efc51ee739b5dc1d231d11081b61e62c
```

Abra o terminal na pasta que contém `instalar.sh`. Para consultar os pré-requisitos e os arquivos antigos identificados, use a verificação opcional.

```bash
cat VERSION.txt  # no ZIP original, use cat app/VERSION
bash instalar.sh --verificar
```

Para instalar ou atualizar, execute

```bash
bash instalar.sh
```

O instalador confere os hashes de `app/`, a sintaxe Python, os temas e a construção de um canal nas duas visualizações. Depois arquiva a instalação anterior, copia o aplicativo, habilita o serviço do usuário e verifica a versão da API, os nove canais e o Stream Master. Em caso de falha durante a substituição, tenta restaurar a instalação anterior.

Abra **BAM Mixer** pelo GNOME. O nome `bam-mixer-v0938.service` continua válido na 0.9.39. O serviço inicia no login, independentemente da janela. O atalho **VLC via BAM** só aparece quando o instalador detecta o VLC compatível.

### Voltar à instalação anterior

Feche a janela e rode na mesma pasta extraída

```bash
bash instalar.sh --restaurar
```

A restauração utiliza o último registro em `$XDG_STATE_HOME/bam-installer` ou `~/.local/state/bam-installer`. Recupera os arquivos instalados, o serviço e os atalhos. Os ajustes pessoais continuam no perfil do usuário. Guarde a cópia de recuperação.

### Antes de formatar ou migrar de computador

Copie os diretórios existentes `~/.config/bam-mixer-v0938/` e `~/.config/bam-rust/` para outro disco, respeitando `XDG_CONFIG_HOME` se personalizado. Preserve também plugins e presets próprios. A recuperação local do instalador não substitui um backup externo. Verifique o conteúdo exportado pelas ferramentas antigas antes de confiar nelas para preferências novas.

<a id="ferramentas-da-arvore-0938"></a>

## Ferramentas da árvore 0.9.38

Esta referência conserva os procedimentos anteriores por versão. Use as instruções antigas somente na [árvore correspondente](https://github.com/MMPhillip/BAM-Bazzite-audio-mixer-rust/tree/ce60a19e1ea5ca66440c6e6b917ba0be72d1c525). Na árvore atual, `instalar-legacy.py --rollback` conserva a reversão da instalação legada 0.9.38. A instalação normal usa o novo `instalar.sh`. Alguns tratam do conjunto original de oito canais, antes da inclusão do Chat. Escolha o procedimento da instalação de origem. Evite misturar os mecanismos de atualização e reversão do checkout e do ZIP.

### Exportação portátil antes de reinstalar o sistema (v0.9.38.13)

```bash
python3 tools/bam-backup.py --export "$HOME/Downloads/BAM-perfis.zip"
```

Mova o ZIP para fora do disco a ser formatado. Depois da reinstalação e antes de abrir o BAM:

```bash
python3 tools/bam-backup.py --check /caminho/BAM-perfis.zip
python3 tools/bam-backup.py --restore /caminho/BAM-perfis.zip
```

O arquivo contém somente configurações pessoais permitidas e seus hashes. A restauração não substitui perfis existentes, não executa com serviço BAM ativo e não instala o aplicativo nem o pool de sinks. Para um sistema limpo, instale primeiro os arquivos do BAM e o pool e restaure perfis antes de iniciar o controlador.

### Baixar e atualizar sem localizar arquivos manualmente (v0.9.38.19)

Com o repositório público, execute como usuário normal:

```bash
mkdir -p ~/Downloads
curl -fL https://raw.githubusercontent.com/MMPhillip/BAM-Bazzite-audio-mixer-rust/main/tools/bam-fetch-update.py -o ~/Downloads/bam-fetch-update.py
python3 ~/Downloads/bam-fetch-update.py --inspect
```

O `--inspect` verifica o download e informa a versão; não modifica o BAM instalado. Para instalar a versão mais recente em instalação existente, faça backup dos perfis, feche a janela BAM e execute:

```bash
systemctl --user stop bam-mixer-v0938.service
python3 ~/Downloads/bam-fetch-update.py --check
python3 ~/Downloads/bam-fetch-update.py --upgrade
systemctl --user start bam-mixer-v0938.service
```

**Não execute `--upgrade` caso o `--check` falhe.** O bootstrap não inicia ou para serviços automaticamente. Ele usa o mesmo mecanismo de histórico e rollback do atualizador sucessivo.

### Atualizações sucessivas preservando histórico (v0.9.38.18)

A ferramenta **nova** `tools/bam-upgrade-repeatable.py` substitui o atualizador de uso único em futuras versões. Ele preserva as cópias antigas e escreve cada transação em `~/.local/state/bam-upgrade-v0938/transactions/VERSAO/`. Não altera o PipeWire, perfis ou serviços.

Com a interface BAM fechada e com backup portátil dos perfis:

```bash
systemctl --user stop bam-mixer-v0938.service
python3 tools/bam-upgrade-repeatable.py --check
python3 tools/bam-upgrade-repeatable.py --upgrade
systemctl --user start bam-mixer-v0938.service
```

Para ver o histórico: `python3 tools/bam-upgrade-repeatable.py --history`.

Para reverter **a transação sucessiva mais recente**, feche o BAM, pare o serviço e execute `python3 tools/bam-upgrade-repeatable.py --rollback`. A reversão verifica o inventário anterior e atual com SHA-256. O script legado `tools/bam-upgrade.py` foi mantido apenas para a própria migração antiga, não para atualizar para a versão atual.

### Atualização de BAM existente (v0.9.38.15, procedimento antigo)

O atualizador abaixo **não é** instalador de Bazzite limpo e **não reinicia** serviços nem PipeWire. Faça primeiro backup portátil do perfil e feche a UI BAM.

```bash
systemctl --user stop bam-mixer-v0938.service
python3 tools/bam-upgrade.py --check
python3 tools/bam-upgrade.py --upgrade
systemctl --user start bam-mixer-v0938.service
```

Uma cópia integral dos arquivos antigos permanece em `~/.local/state/bam-upgrade-v0938/previous-app`, com manifesto de hashes. Para retornar, feche a UI, pare o controlador e execute `python3 tools/bam-upgrade.py --rollback`. O instalador recusa se houve alterações nos arquivos desde a migração. Não altera os perfis ou o pool de oito canais e não tenta resolver restos de serviços antigos automaticamente.

### Instalação unificada em sistema limpo (v0.9.38.14)

```bash
python3 tools/bam-deploy.py --check
python3 tools/bam-deploy.py --install-fresh
```

O instalador prepara pool, backend, UI, serviço de usuário, atalho e autostart GNOME, sem habilitar o controlador no boot nem iniciar o PipeWire. Requer novo login/boot para disponibilizar os oito sinks; o GNOME inicia o BAM após 10 segundos da sessão.

**Não use esta opção sobre um BAM existente:** arquivos conhecidos, atalhos e unidades em conflito fazem a instalação ser recusada. O script não remove diretórios antigos nem tenta resolver serviços legados automaticamente. Depois de parar a API, pode ser revertido com `python3 tools/bam-deploy.py --rollback`, somente se todos os arquivos forem idênticos aos instalados.

### Migração do pool antigo para nove canais — Chat (v0.9.38.23)

O novo cartão `Chat` usa uma saída própria `bam_chat`; não é um alias de Game, Browser ou Aux. **Não apague nem substitua `96-bam-fixed-sinks.conf` da instalação existente.** O processo de atualização normal substitui apenas arquivos do programa. Para tornar o nono sink persistente, adicione o arquivo suplementar com o inicializador atualizado:

```bash
curl -fL https://raw.githubusercontent.com/MMPhillip/BAM-Bazzite-audio-mixer-rust/main/tools/bam-fetch-update.py -o ~/Downloads/bam-fetch-update.py
systemctl --user stop bam-mixer-v0938.service
python3 ~/Downloads/bam-fetch-update.py --check
python3 ~/Downloads/bam-fetch-update.py --upgrade
python3 ~/Downloads/bam-fetch-update.py --chat-check
python3 ~/Downloads/bam-fetch-update.py --chat-install
systemctl --user start bam-mixer-v0938.service
```

Pare em qualquer erro de pré-checagem. `--chat-install` somente grava `97-bam-chat.conf` e não toca em sinks ou módulos já carregados. O Chat fica aguardando até a próxima sessão PipeWire/login. Depois de sair e entrar novamente no GNOME, verifique com `python3 ~/Downloads/bam-fetch-update.py --chat-verify`. Não reinicie o PipeWire enquanto estiver usando áudio/OBS. Os perfis de até oito canais preexistentes preservam seus nomes, IDs e volumes; o novo Chat é acrescentado vazio e pode receber aplicações manualmente.

Em instalação limpa, o instalador unificado e `instalar-pool.py` já usam o pool integral de nove sinks. Não aplique o instalador limpo sobre o sistema existente.

### Pré-requisitos

- Bazzite/Fedora com PipeWire, pipewire-pulse, WirePlumber, `pactl`, Python 3 e GTK4/PyGObject.
- Oito sinks do pool `bam_*` corretamente declarados (v0.9.33).
- Serviços e timers do backend antigo desativados (`bam-rust-*`, `bam-audio.service`, etc.). A branch de arquivo preserva esses códigos apenas para referência.

### 1. Pool permanente

```bash
python3 pool/instalar-pool.py --check
# Só se o pool ainda não existir:
python3 pool/instalar-pool.py --apply
```

Consulte o `--help` e o README de v0.9.33 antes de alterações. Mudanças da configuração PipeWire podem requerer novo login/reboot. Não remova os oito canais se os outros componentes já os usam.

### 2. Mixer e controlador

```bash
python3 instalar.py --check
python3 instalar.py --apply
```

O instalador cria serviço de usuário `bam-mixer-v0938.service`, configura a interface e tenta inicializar a API **uma vez**. Não ativa o serviço no login. Evite `systemctl --user enable` nesta arquitetura.

### 3. Abrir manualmente / início atrasado

```bash
systemctl --user start bam-mixer-v0938.service
~/.local/bin/bam-mixer-v0938
```

Para automatizar **apenas depois do login gráfico GNOME, aguardando 10 s**:

```bash
python3 startup/instalar.py --check
python3 startup/instalar.py --apply
python3 startup/instalar.py --status
```

O `startup.py` mantém no máximo uma instância da interface e não cria serviço de boot. Isso não pode corrigir congelamentos observados antes do GDM/login.

### 4. Saída Monitor automática ou manual

```bash
python3 tools/saida-bam.py --list
python3 tools/saida-bam.py --auto
python3 tools/saida-bam.py --status
# Ou, selecionar identificador exibido na lista:
python3 tools/saida-bam.py --set 'id_exato_atual'
```

**Nunca codifique um modelo de headset, browser ou player.** O nome de uma saída pode mudar quando o dispositivo muda o perfil ou após reiniciar.

### 5. OBS

Selecione o monitor `bam_stream_master_v1.monitor` na fonte de captura de áudio do OBS (se disponível). Verifique a origem com `python3 tools/diagnosticar-obs.py`.

### Recuperação / falhas

```bash
journalctl --user -u bam-mixer-v0938.service -n 80 --no-pager -l
python3 tools/diagnosticar-rota.py
python3 tools/saida-bam.py --list
```

Se não houver som, defina primeiro uma saída física em Configurações do GNOME. Na API, selecione Monitor automático; o controlador deve reconstituir pontes próprias de forma pontual, sem afetar módulos de terceiros. Evite reinicializações repetidas do PipeWire e do GNOME.

### Reversão

```bash
python3 startup/instalar.py --restore   # apenas se instalado
python3 instalar.py --rollback
```

Os arquivos de perfis dos cartões e o pool v0.9.33 permanecem. O `--rollback` do instalador consolidado requer que lançador e arquivos estejam no estado esperado; atualizações futuras devem preservar a capacidade de reversão com backups específicos.
