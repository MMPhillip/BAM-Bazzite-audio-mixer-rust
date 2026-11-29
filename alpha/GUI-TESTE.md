# Teste da interface BAM GNOME / Wave Link Classic em GTK4 Rust

O arquivo `iniciar-interface.sh` abre a janela GTK4 Rust que reproduz
o layout aprovado no BAM anterior: cartões verticais com nomes livres,
ícones pequenos dos aplicativos, dois faders, vínculo, inclusão na Stream,
e seção OUTPUTS com masters. A janela pode ser redimensionada e o
workspace permanece centralizado.

**O que testar:** layout compacto/maximizado, clique em Adicionar Canal,
edição do nome, associação/desvinculação de apps, deslizar faders Monitor e
Stream, vínculo proporcional inclusive em 0%, botão de Stream e persistência
ao fechar e reabrir.

**Limitação importante:** esta é uma aplicação GTK4 nativa real, mas o
processamento de áudio e os medidores ainda não estão conectados. Não
interpretar níveis como áudio medido; a janela mostra “— dBFS” onde
não há captura. Faders e masters guardam preferências somente.

No Bazzite, extraia o ZIP do projeto completo e execute na pasta extraída:

```bash
bash ./iniciar-interface.sh
```

O estado é separado do BAM existente, em
`~/.local/state/bam-rust-gtk-alpha`. O aplicativo não modifica
os arquivos do mixer Python e não inicia serviços PipeWire. Você pode
testá-lo enquanto a versão anterior segue em funcionamento.

**Reversão:** feche a janela e apague a pasta extraída. Para descartar
as preferências da prévia, apague somente
`~/.local/state/bam-rust-gtk-alpha`.

O teste de áudio Rust experimental continua disponível separadamente
pelo `iniciar-alpha.sh`, mas não é necessário para abrir a interface.
