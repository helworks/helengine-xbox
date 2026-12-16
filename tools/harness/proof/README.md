# Prova Code do Xbox original

O revisor funciona sem iniciar o xemu. Ele lê os registros privados de quatro
partidas frias, na ordem A1, A2, B1 e B2. Cada diário começa na primeira
instrução da máquina e termina com o encerramento da geração. O vídeo cobre
apenas o Demo Disc, a partir da primeira parada observada em MenuComponent
depois de armar a janela do menu visível em cada partida. A inicialização do
console e o carregamento inicial ficam fora do vídeo e continuam auditáveis
no diário privado. O verificador rejeita imagens iniciais uniformes. Confirme
também por inspeção do PNG inicial que a cena é o menu do Demo Disc.

## Critérios e origem do tempo

Use `python -B tools/harness/proof/pins.py` para conferir os valores candidatos
da política contra os artefatos revisados em
`../builds/helengine-xbox/xbox/harness` e a rota em `runtime/record.py`. O comando
lê o par de builds, ambas as ISOs, os executáveis, os mapas, os recibos de
compilação e a configuração do produtor. Ele não lê o resultado da execução
nem reescreve `policy-v1.json`. Confira qualquer mudança de build, versão ou
janela antes de atualizar a política.

* A primeira parada no menu define `firstFrame`, o VBlank absoluto anterior ao
  primeiro quadro do vídeo. O revisor exige o mesmo ponto nas quatro partidas.
  Os avanços iniciais cobrem o trecho de controle neutro até `armMenu - 1`
  em blocos consecutivos de 300 quadros e um último bloco com o restante.
  Os passos seguintes são unitários. Uma parada de depuração avança zero
  quadros e precisa corresponder a um breakpoint armado, evento e registradores.
* A janela usa passos relativos de 1 até o tamanho da rota. O quadro N é a
  imagem nativa do VBlank `firstFrame + N`. A captura adicional no último
  VBlank confirma estabilidade e não acrescenta amostras ao vídeo.
* O revisor confere o caminho da ISO, a geração, os comandos persistentes,
  os intervalos virtuais de código, EIP e ECX, o cenário, os contadores e o
  resultado. Ele segue os ponteiros dos dois textos da tela na memória da
  cena e verifica a aritmética da versão A ou B.
* Todos os PNGs devem conferir com a resposta de screenshot do bridge,
  incluindo tamanho e hashes do PNG e do RGB decodificado. Cada repetição da
  mesma versão deve reproduzir as imagens em ordem e o valor final. A e B
  devem apresentar diferença de imagem e de resultado.
* O revisor reconstrói o identificador da gravação, cada chamada e resposta do
  servidor Code, as quatro recusas e as leituras do resultado enquanto o
  convidado continuava congelado.

## Verificação e empacotamento

No Windows, use Python 3.11 ou posterior com Pillow, Node.js, o checkout irmão
helworks.github.io e FFmpeg com ffprobe, libx264rgb, libx264 e libx265.
Aponte HELWORKS_SWEET_TEMP, TEMP, TMP e TMPDIR para a própria reserva privada
confirmada do Sweet Storage. O diretório local de apresentação precisa estar
fora do site e na mesma unidade do pacote privado.

```powershell
$run = (Resolve-Path ../builds/helengine-xbox/xbox/harness/proof).Path
$notes = Join-Path (Split-Path $run) endpoint-review.json
$public = Join-Path $env:HELWORKS_SWEET_TEMP xbox-code
python -B tools/harness/proof/test_proof.py
python -B tools/harness/proof/xbox_proof.py build $run $public --endpoint-review $notes
python -B tools/harness/proof/xbox_proof.py review $run $public --endpoint-review $notes
```

O arquivo privado opcional `endpoint-review.json` guarda a leitura visual
dos quatro PNGs finais, separada do registro original e da política. Inclui
`runId`, o número relativo `frame` e um objeto `images` com uma entrada por
partida contendo `pngSha256`, `updates` e `result`. O revisor verifica o vínculo
com os arquivos antes de descrever a diferença entre tela e memória nas três
línguas. A leitura visual não decide a aprovação do Code. Sem esse documento,
omita a opção em ambos os comandos para descrever somente os resultados em
memória. Use as mesmas entradas no build e na revisão.

O master RGB sem perdas e as duas versões de apresentação preservam todos os
quadros das janelas na ordem original, a 60 fps, 640 × 480 e sem áudio.
Cada versão de apresentação deve caber em 2.000.000 bytes. O revisor verifica
cada timestamp com ffprobe, o hash RGB do master decodificado e os bytes de
uma nova transcodificação dos dois vídeos. Use a mesma versão do FFmpeg na
mesma máquina.

A validação Node usa a projeção e os validadores do site. O comando build
só instala os diretórios locais depois da aprovação integral e tenta reverter
uma instalação interrompida. Em caso de falha na reversão, preserve a reserva
e verifique o caminho de recuperação informado. O comando review lê a
evidência preservada sem substituí-la. Nenhum comando publica no site.

Mantenha privados os registros, os quadros, a gravação, os dados de memória,
o diretório bundle e os artefatos de build. A apresentação local contém
apenas clip.mp4, clip-h264.mp4, manifest.json, timeline.json e receipt.json.
