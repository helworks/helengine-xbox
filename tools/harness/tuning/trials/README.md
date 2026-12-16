# Ensaios do Xbox original

Use o WSL na raiz de helengine-xbox, com `HELWORKS_SWEET_TEMP` apontando para uma reserva própria do Sweet Storage em /mnt/c/sweet-temp. A reserva deve conter em xbox as dependências, o candidato de referência e o firmware cobertos por `runtime/runtime.sha256`, além do Demo Disc `current-rendering.iso`. O script verifica o hash da mídia antes do lançamento. O pacote experimental fica em `../builds/helengine-xbox/xbox/harness/tuning/host`.

```bash
base=../builds/helengine-xbox/xbox/harness/tuning
bash tools/harness/runtime/run.sh -- tools/harness/tuning/trials/run.py stock cpu gpu both model dvd hdd
python3 -B tools/harness/tuning/trials/review.py "$base"
```

Cada processo começa congelado antes da primeira instrução. A sequência usa o mesmo Xvfb privado, sem áudio, com controle neutro. Cada geração recebe uma cópia separada do HDD, descartada após a confirmação da parada e a coleta de logs. Os arquivos de cada réplica são substituídos no diretório fixo `trials`. Os identificadores de cada processo, o hash do binário e o conjunto de patches são validados com a configuração ativa registrada pelo próprio host. Nenhum resultado é elegível para classificação.

## Duas réplicas por perfil

Todos os perfis chegaram a 60 VBlanks, um segundo de relógio virtual, no primeiro bloco solicitado. O primeiro desenho é o VBlank inicial com contador de desenhos NV2A positivo. Pode incluir atividade de inicialização antes da cena. O encerramento gerenciado não grava o selo de saída do trace. A revisão aceita essa ausência, confere os registros de cada campo e exige a contagem exata de avanços e a parada do processo.

| Perfil | Configuração | Primeiro desenho A / B | Desenhos acumulados A / B | Despachos A / B |
| --- | --- | --- | --- | --- |
| stock | CPU e GPU a 100%, I/O host | 41 / 41 | 1 / 1 | 431 / 431 |
| cpu | CPU a 800% | 6 / 6 | 47.146 / 47.146 | 350.557 / 350.557 |
| gpu | PTIMER a 800% | 41 / 41 | 1 / 1 | 431 / 431 |
| both | CPU e PTIMER a 800% | 6 / 6 | 47.146 / 47.146 | 350.557 / 350.557 |
| model | I/O modelado a 1× | 41 / 41 | 1 / 1 | 431 / 431 |
| dvd | Leitura e busca DVD a 16× no modelo | 41 / 41 | 1 / 1 | 431 / 431 |
| hdd | Leitura e escrita HDD a 16× no modelo | 41 / 41 | 1 / 1 | 431 / 431 |

As 14 sessões confirmaram o escalonamento de tempo da CPU e nenhuma registrou leitura do PTIMER. O perfil de GPU altera apenas esse temporizador. O modo de I/O `model` produz um recibo `paced` e atua no relógio monotônico do host. Os registros comprovam configuração e progresso gráfico. Não permitem estimar vazão física, ganho da GPU ou tempo de carregamento do menu. O campo `step_ns` cobre a chamada de avanço completa no host, incluindo controle e emulação.

## Sonda de memória

Após produzir `ram/game.iso` e o respectivo `manifest.json`, execute as duas capacidades em outra sessão privada.

```bash
bash tools/harness/runtime/run.sh -- tools/harness/tuning/trials/run.py ram64 ram128 --limit 960 --repeat A
python3 -B tools/harness/tuning/trials/review.py "$base" --ram
```

A leitura da sonda usa 64 bytes no endereço virtual indicado no manifesto. O verificador de RAM exige a capacidade observada no kernel, os endereços físicos e o digest da leitura de volta.

A sonda com entrada direta `2eedf788` terminou nos dois casos no campo 600. Em 64 MiB o teste passou. Em 128 MiB o host registrou 134.217.728 bytes mapeados, mas o kernel convidado reportou 16.384 páginas de 4 KiB, ou 64 MiB. Ambas as leituras retornaram status 3, digest 1.927.863.749, zero erros e nenhum bloco acima de 64 MiB. A expansão foi reprovada nessa configuração. A revisão de RAM valida o conteúdo observado separadamente da capacidade solicitada e termina com código de falha se houver divergência.

## Auditoria offline do DVD e do HD

Use o WSL na raiz de helengine-xbox com a reserva própria em
`HELWORKS_SWEET_TEMP`. O teste requer Python 3 e `cc`. Não inicia xemu.

```bash
base=../builds/helengine-xbox/xbox/harness/tuning
python3 -B tools/harness/tuning/trials/io_audit.py "$base"
```

O auditor fixa o conjunto de 12 recibos de 16/12/2026 por SHA-256.
Usa stock, model, dvd e hdd em A e B, mais quatro partidas de
`ptimer/entry-r2/measurements-96cb3ce0e0099890`. Uma nova gravação
nos mesmos diretórios exigirá revisão dos hashes antes de outra comparação.

### Dados observados

As oito partidas curtas usaram o mesmo DVD e o mesmo modelo de HD.
A tabela mostra a duração em milissegundos da chamada completa de avanço
de 0 a 60 VBlanks, com CPU e GPU a 100%. As diferenças são relativas
ao tempo da mesma réplica de model. Valores positivos indicam mais tempo.

| Perfil | A (ms) | B (ms) | Diferença A | Diferença B |
| --- | ---: | ---: | ---: | ---: |
| stock, sem espera artificial | 4243,4 | 3311,4 | — | — |
| model, 1× | 3186,2 | 2469,7 | referência | referência |
| dvd, leitura e busca 16× | 3120,7 | 2568,4 | −2,1% | +4,0% |
| hdd, leitura e escrita 16× | 3346,7 | 3034,5 | +5,0% | +22,9% |

No DVD o sinal da diferença muda entre réplicas. No HD o avanço completo
demorou mais nas duas. A variação entre A e B de model chega a 716,5 ms.
A janela termina durante o boot. Com duas partidas por perfil e sem
contagem das operações de mídia, esses tempos não isolam a leitura.

As quatro partidas mais longas de entry-r2 usaram outra ISO em modo
host. Em cada uma, o auditor localiza o XBE dentro da ISO e usa a seção
`.data` para vincular o endereço virtual `0x32c000` ao deslocamento
3.803.136 no disco. Em F480 e F540, os 192 bytes observados em memória
coincidem com os bytes da imagem, incluindo o marcador `XBPTIMR!`.
Em F600, o mesmo endereço contém a sonda executada. Isso confirma que
o trecho do executável chegou à memória do jogo. Essas partidas não
comparam velocidades e não participam da tabela de F60.

### Custos do modelo em relógio simulado

O teste confere a identidade do host e o hash do patch de I/O 0028,
compila a própria rotina C do patch em uma pasta temporária e reproduz
os fatores dos 12 recibos. A verificação exige o mesmo recibo de I/O
e calcula independentemente cada espera, incluindo o arredondamento
para cima e o acréscimo de busca em leitura DVD descontínua.

| Operação de teste | 1× (ns) | 16× (ns) |
| --- | ---: | ---: |
| DVD, leitura sequencial de 2 KiB | 244.141 | 15.259 |
| DVD, busca | 20.000.000 | 1.250.000 |
| HD, leitura de 64 KiB | 1.953.125 | 122.071 |
| HD, escrita de 64 KiB | 2.604.167 | 162.761 |

Cada operação de teste parte sem fila. O modo host adiciona zero espera.
Os tetos de escrita de 24 e 384 MiB/s são parâmetros do modelo.
Os 12 lançamentos registraram o mesmo hash de modelo de HD e caminhos
privados distintos. As cópias foram descartadas e os registros não incluem
contadores por requisição, bytes escritos ou leitura de volta do HD.
Por isso `observed_media_throughput` e `observed_hdd_writes` ficam
`null`. Não é possível concluir que o jogo gravou dados nem medir
ganho de vazão do HD ou do DVD com esses registros.
