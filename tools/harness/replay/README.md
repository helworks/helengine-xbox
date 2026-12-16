# Replay do Xbox original

O cliente compara quatro partidas iniciadas antes da primeira instrução. Nenhuma delas usa save, load, escrita de memória ou o método de Timeline. O teste cobre os 16 botões digitais disponíveis na porta 0, incluindo L e R em curso completo. A precisão dos eixos analógicos fica fora desta prova.

## Preparação e sondas

O diretório privado de entrada é `builds/helengine-xbox/xbox/harness/iteration/native/Replay`, com `game.iso`, `default.xbe`, `main.exe` e `main.map`. O revisor também usa `pair/Replay/staged-content` para conferir a imagem. O ambiente isolado e as dependências do xemu vêm de `../runtime/run.sh`. Use uma reserva própria de Sweet Storage em `HELWORKS_SWEET_TEMP`, convertida para o caminho absoluto em WSL na coleta e para o caminho Windows nos testes e no empacotamento.

Execute no diretório de helengine-xbox. Cada saída requer uma pasta nova e absoluta. Use para os testes de rota subpastas da reserva. Na execução definitiva indique o destino permanente de evidência privada.

```bash
bash tools/harness/runtime/run.sh -- tools/harness/replay/record.py "$PROBE" --arm 560 --origin 920 --locate
bash tools/harness/runtime/run.sh -- tools/harness/replay/record.py "$SHIFT" --arm "$ARM" --origin "$ORIGIN" --probe-shift
bash tools/harness/runtime/run.sh -- tools/harness/replay/record.py "$RUN" --arm "$ARM" --first-frame "$FIRST" --origin "$ORIGIN"
```

- A sonda `--locate` procura a primeira execução de Update até o limite de busca e imprime a origem medida. Se imprimir que o hit ocorreu antes do quadro K, FIRST é K menos um. O segundo avanço mantém 30 quadros neutros após K.
- `--probe` testa uma origem fixa com A. `--probe-shift` atrasa A um quadro e conserva o instante de soltura. Escolha uma origem em que as duas sondas tenham o mesmo estado inicial e apresentem digest diferente nos dois pontos seguintes. Uma sonda não produz prova pública.
- `--trace` também imprime o estado a cada passo da pressão e soltura da sonda. Use a fase observada dos Updates para avaliar uma nova origem quando o jogo não distinguir um atraso de um quadro.
- Fixe na política de revisão os parâmetros de rota e as identidades dos binários e do conteúdo. O revisor recusa diferenças entre a política revisada e o vínculo registrado no manifesto.

## O que é comparado

A primeira partida grava as entradas aceitas e os limites de cada avanço em `movie.json`. A segunda reabre o arquivo, verifica o vínculo com a máquina, configuração, fontes do produtor, executáveis e disco, e aplica a sequência. Cada botão permanece ativo por 12 vblanks e solto por outros 12. Os dois controles negativos trocam apenas a primeira pressão por B ou mantêm um quadro neutro antes de 11 quadros de A. Ambos terminam após a primeira soltura.

Em cada partida, o breakpoint de execução congela a CPU na função identificada pelo mapa, PE e XBE. A leitura do código virtual confirma os bytes esperados. O campo de estado do componente vem do objeto observado na entrada da função. O oráculo local simula Tick, Held, Seen, Released e Digest para cada atualização, aceitando uma única transição compatível com a latência de leitura do controle.

Os 33 pontos da gravação devem coincidir com os da reprodução em relógios, registradores, endereço e conteúdo do estado de jogo e SHA-256 da RAM física inteira. Os controles negativos começam iguais e devem divergir em digest e RAM após a pressão e após a soltura. São 80 leituras de 64 MiB no total. Cada arquivo privado `.ramz` contém 1.024 blocos zlib de 64 KiB, cada qual precedido pelo comprimento comprimido em quatro bytes little-endian.

O botão inválido e a porta 1 precisam preservar integralmente o estado observado e o quadro. A sequência do bridge avança exatamente uma vez por recusa. Em `src/xemu_bridge.rs` do EmuCap, `handle_request` incrementa `boundary_seq` antes de examinar o resultado da requisição. A lista `OBSERVATION_METHODS` em `xemu_bridge/observation.rs` inclui as leituras e exclui `set_input`. Assim, a transição de `f710#s38` para `f710#s39` é esperada mesmo quando `parse_input` rejeita o comando antes de enviá-lo ao jogo. Dentro de cada leitura de 64 MiB as épocas de parada e mapeamento devem permanecer iguais e constantes.

## Revisão e publicação

```powershell
python -B tools/harness/replay/test_replay.py
python -B tools/harness/replay/xbox_proof.py build $RUN $PUBLIC
python -B tools/harness/replay/xbox_proof.py review $RUN $PUBLIC
```

Os testes usam um convidado simulado e um bloco de RAM por ponto. Python com Pillow, FFmpeg, ffprobe e Node são necessários para validar os arquivos e aplicar os verificadores do site. A revisão offline reexecuta a lógica sobre as chamadas preservadas, sem iniciar o emulador. Confere registros, produtor arquivado, recibos de captura, bytes de RAM, vídeo, projeção e os cinco arquivos da pasta pública.

O journal privado cobre o boot desde zero. O master RGB sem perdas concatena as quatro janelas de jogo a partir do primeiro quadro concluído após o hit, sem imagens de BIOS. Os números de arquivo e de origem no registro privado são absolutos. A apresentação reinicia o contador local no hit de cada partida. Cada vblank completo da janela corresponde a um PNG nativo e a uma amostra de vídeo a 60 Hz. Os clipes HEVC e H.264 têm 640 × 480 pixels e nenhum áudio. Os checks de boot resumem no início de cada janela as verificações privadas anteriores.

A pasta `RUN/bundle` e as demais evidências de RUN permanecem privadas. Gere PUBLIC em uma pasta nova fora do site e do bundle. Use somente os dois clipes, manifesto, recibo e linha do tempo de PUBLIC para a publicação.
