# Entrada alternativa da sonda PTIMER

A primeira captura stockA em `measurements-9be6c072a0d85f91` preservou
o marcador até F1200 com contador zero. O último desenho ocorreu em
F568. A medição após a primeira espera de VBlank não foi alcançada.
Os dados não determinam a causa. O primeiro disco e o diário permanecem
no diretório original.

No mesmo ambiente privado do [roteiro](README.md), gere a outra imagem
no Windows e execute no WSL quando a sessão estiver disponível.

```powershell
python -B tools/harness/tuning/ptimer/build.py --entry
```

```bash
bash tools/harness/runtime/run.sh -- tools/harness/tuning/ptimer/observe.py --entry --gpu 8000 --repeat A --limit 900
```

O diretório separado `tuning/ptimer/entry-r2` contém o disco de SHA-256
`74f404627fd7ef3727e984c567191e12369c40c15a9834122d7ba4aa102556df`
e o manifesto de SHA-256
`f1e49ef97d2291997d64bbabde8d0c1536c0b9da47f98df2723ef5374ba9356c`.

Esta variante insere uma chamada direta antes da função principal do
Demo Disc, recompilada com outro nome na cópia privada do SDK. Se os
divisores estiverem zerados, aguarda o retorno com sucesso de
`pb_init`. O registro reservado no deslocamento 28 indica 1 para a
entrada, 2 após inicialização do pbkit ou 3 durante essa inicialização.
Status 6 indica falha do pbkit. O leitor exige que as duas partidas
tenham a mesma origem de amostra e o mesmo divisor não nulo, estável.
A origem 2 ainda exige a fração de relógio conhecida do pbkit.

Os ordinais 1, 5, 9 e 13 contam chamadas locais da sonda. Entre chamadas
consecutivas há uma espera de 16 ms via SDK. O cálculo usa o tempo medido
pelo contador do kernel. A espera pode mudar o tempo de inicialização
do jogo. Esta medição de PTIMER não serve para estimar o tempo de boot,
a taxa de apresentação ou a vazão de desenhos.

## Resultado em 16/12/2026

A variante de entrada foi executada com --repeat AB. A série final
measurements-8b52e9758ee0a2f0 encerrou as quatro gerações com sucesso.
O código chegou ao estágio 1 e foram recuperadas quatro amostras por
partida em F600. A referência do kernel foi de 3.375.000 Hz, o numerador
16.276 e o denominador 61.035. O resumo verificável está em [measurements.json](measurements.json).

| Perfil GPU | Frequência do contador A e B | Razão |
| --- | ---: | ---: |
| 100% | 874.999.549,34 Hz | 1 |
| 8000% | 69.999.963.849,32 Hz | 80 |

A razão deriva do tempo virtual entre as amostras. A sonda mede o
temporizador lido pelo convidado. Não mede rasterização nem taxa de
quadros. Uma série anterior gerou o resumo, mas o lançador terminou
com erro ao procurar o Xvfb. A série acima foi refeita desde o início
com o lançador estável e a base compactada.
