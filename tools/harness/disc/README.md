# XISO do Xbox original

O preparo usa o `extract-xiso` da imagem NXDK local fixada em `offline.py`, sem rede. A opção `-m` desativa alterações automáticas no XBE. As prévias subsequentes usam apenas Python 3.11.

Execute nesta pasta após a geração de `pair/{A,B,Replay}/staged-content` e de `iteration/native/{00,01,Replay}/default.xbe`. Os caminhos são relativos a `builds/helengine-xbox/xbox/harness`. Indique em `HELWORKS_SWEET_TEMP` o caminho absoluto da reserva privada do Sweet Storage. Os diretórios de modelo e as imagens de saída devem ser novos.

```powershell
python -B offline.py $env:HELWORKS_SWEET_TEMP --publish
python -B offline.py $env:HELWORKS_SWEET_TEMP --replay --publish
python -B test_disc.py $env:HELWORKS_SWEET_TEMP
```

O primeiro comando exige conteúdo idêntico em A e B, prepara `iteration/disc/model/game.iso` e publica `game.iso` em cada pasta nativa 00 e 01. O segundo usa os dados específicos de Replay, prepara `iteration/disc/replay/game.iso` e publica a imagem em `iteration/native/Replay`. O teste extrai os dados com o SDK e compara cada arquivo em uma imagem comum e em outra com XBE maior. Também testa a rejeição de corrupção.

Para uma nova edição apenas de código, use `python -B package.py CAMINHO_XBE PASTA` ou chame `preview(xbe, folder)` com objetos `Path`. A pasta de edição deve existir e estar livre de `game.iso`. A função devolve o caminho da imagem e compara o XBE gravado com a entrada. Se o novo XBE ultrapassar os setores disponíveis, a função realoca o arquivo no fim do disco e atualiza o tamanho do volume. Os demais arquivos mantêm sua localização.

A linha de comando executa também `verify(image, xbe)` e imprime os hashes SHA-256. Para uma edição de Replay, informe `--model` e `--content` com a imagem e a pasta de conteúdo próprias de Replay. Em Python, use os argumentos nomeados `model` e `content` em `preview` e `content` em `verify`.

O processo mantém uma cópia do modelo em memória até a mudança de caminho ou data de modificação. Se os dados do jogo mudarem, prepare outro modelo. A validação compara a árvore XDVDFS com os arquivos da variante e verifica a estrutura do executável. A execução no emulador é uma etapa separada.
