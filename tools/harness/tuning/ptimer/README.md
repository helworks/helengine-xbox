# Sonda de tempo NV2A no Xbox

O objetivo é medir o relógio PTIMER lido pelo jogo. A medição não
determina a velocidade de rasterização, o tempo de GPU por desenho
nem a taxa de apresentação do jogo.

## Construção e verificação offline

No Windows com `HELWORKS_SWEET_TEMP` apontando para a reserva própria,
kit A e modelo de disco disponíveis, execute na raiz do projeto

```powershell
python -B tools/harness/tuning/ptimer/build.py
```

O SDK local usa até duas CPUs. Apenas a cópia privada de `session.mk`
recompila `XboxVideo.obj` com uma unidade que inclui o original.
O kit, o código gerado, a sonda de memória e os ensaios anteriores ficam
intactos. O disco, o mapa e os executáveis ficam em
`builds/helengine-xbox/xbox/harness/tuning/ptimer`.
A primeira versão verificada usa SHA-256

- `game.iso` · `afe6d8701d7e11b0b74788627de26fe9a7befe466654b1bd9c5f826f6bbd5daa`
- `manifest.json` · `b7c82cbb79e7bb8d0e7abce25f936b7663aedf7fb741366f785792c2189e0931`

O teste WSL usa registradores simulados, sem inicializar xemu. Use
`HELWORKS_SWEET_TEMP` em `/mnt/c/sweet-temp/` e execute

```bash
python3 -B tools/harness/tuning/ptimer/test_ptimer.py -v
```

## Ensaio privado

Com o pacote de runtime Xbox na reserva verificada, xemu livre e
`HELWORKS_SWEET_TEMP` no WSL, execute na raiz de helengine-xbox

```bash
bash tools/harness/runtime/run.sh -- tools/harness/tuning/ptimer/observe.py --gpu 8000 --repeat AB --limit 1200
```

Cada repetição usa duas partidas frias no ambiente privado, uma com
GPU a 100% e a outra no percentual informado. CPU fica a 100%, RAM a
64 MiB e I/O em modo host. Para uma dupla preliminar use `--repeat A`.
O script verifica os hashes do disco e do host, o ambiente do processo,
a leitura via MCP, os contadores PTIMER do host e o encerramento.
Escreve apenas em uma nova pasta `ptimer/measurements-*` para cada ensaio
durável. Os dados brutos de cada geração ficam em `trial.json` com o
journal, os logs e a telemetria NV2A ao lado. O resumo só é produzido
quando todas as duplas passam. Não há classificação de desempenho.

## Leitura

A sonda observa os retornos 1, 5, 9 e 13 de `pb_wait_for_vbl()`
após inicialização pelo pbkit. Os ordinais pertencem ao jogo e podem
ser diferentes dos números de quadro usados pela sessão.
O relatório ocupa 192 bytes na memória `cpu` em `0x32c000`.
O cabeçalho de 32 bytes inclui `XBPTIMR!`, status, ordinal, total
de amostras, frequência de referência de 64 bits e uma palavra reservada.
Status 2 indica conclusão. Status 3, 4 e 5 indicam, respectivamente,
divisor ou frequência inválidos, mudança de frequência e falha ao
obter leitura coerente em oito tentativas.

Cada amostra de dez palavras little-endian contém ordinal, numerador,
denominador, parte alta e baixa do PTIMER, contador de desempenho antes
e depois em 64 bits cada e número da tentativa. O código lê alto,
baixo e alto novamente e exige que as duas partes altas coincidam.
O contador usa 56 bits, com os 27 inferiores em TIME_0 deslocados
cinco bits à esquerda. A razão de frequências vem da diferença modular
entre a primeira e última amostra e dos pontos médios de
`KeQueryPerformanceCounter()`, com referência em
`KeQueryPerformanceFrequency()`. A janela de cada leitura deve
caber em 1% do intervalo total. O ensaio admite erro relativo de até
2% na razão entre o perfil solicitado e o controle. Essas tolerâncias
são critérios locais da sonda experimental.
