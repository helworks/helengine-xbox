# xemu NV2A · resumo por VBlank

Aplique `python3 -B tools/harness/tuning/trace/apply.py PATH_XEMU` em uma cópia
descartável do xemu fc24584ce88f0915ad7f04775bb7712c2e3f49ee com EmuCap até
0027, antes de compilar no Linux. O instalador verifica as âncoras em
`hw/xbox/nv2a/nv2a.c` e `hw/xbox/nv2a/pgraph/pgraph.c`, instala um cabeçalho
e rejeita reaplicação.

Defina `HELWORKS_XBOX_TRACE` com o caminho absoluto de um novo arquivo JSONL
em uma pasta privada existente. Use um processo por ensaio. Caminho relativo,
arquivo existente ou falha de abertura geram diagnóstico em stderr. A variável
ausente ou vazia desliga a coleta. O caminho desativado lê a configuração uma
vez antes de iniciar a thread PFIFO e testa a flag nas chamadas instrumentadas.

O formato `helworks.xbox.nv2a.v1` começa com `start`. A thread da vCPU registra
um evento `frame` e descarrega o buffer imediatamente antes de
`xemu_emucap_frame_boundary()`. Um VBlank pode repetir a mesma imagem. A ordem
é a dos callbacks observados. O tracer usa um mutex próprio durante a soma e a
troca dos contadores, libera-o antes de escrever e não força a drenagem da GPU.
A coleta ativa tem custo de sincronização e de escrita. Meça desempenho sem o
tracer para separar esse custo.

| Campo | Leitura |
| --- | --- |
| frame, virtualNs | Ordinal desde 1 e relógio virtual QEMU em nanossegundos. |
| dispatches, words | Retornos de pgraph_method e soma dos valores num_processed, incluindo lotes e fusões. |
| kelvin, unhandled | Chamadas tratadas da classe Kelvin e chamadas sem tratamento de qualquer classe. |
| arrays, vertices | Chamadas DRAW_ARRAYS e soma das contagens solicitadas por elas. |
| indices, inlineWords | Índices de ARRAY_ELEMENT16/32 e palavras de INLINE_ARRAY. |
| merged | DRAW_ARRAYS em que o xemu consumiu mais quatro palavras ao juntar END e BEGIN. |
| draws | Retornos válidos de renderer.ops.draw_end. Uma chamada pode cobrir vários DRAW_ARRAYS. |
| clears, flips, blits | CLEAR_SURFACE, FLIP_INCREMENT_WRITE e NV09F_SIZE com largura e altura positivas. |
| totalDispatches, totalWords, totalDraws | Acumulados desde a primeira amostra, usados para conferir cada linha. |

As demais contagens são do intervalo desde o último VBlank. O primeiro inclui a
inicialização. O retorno de draw_end pode preceder o retorno do método no outro
lado de uma fronteira. Os resumos não preservam comandos brutos, pixels ou
número de chamadas do driver gráfico. O evento `end` resume apenas os quadros
gravados, excluindo trabalho após a última fronteira. Ao exceder 100000 quadros
o gravador emite `limit` e encerra o arquivo.

## Verificação local

Execute `python3 -B tools/harness/tuning/trace/validate.py LOG.jsonl` ou importe
`validate(Path(log), partial=False)`. São exigidos quadros consecutivos, relógio
virtual sem regressão, pelo menos um dispatch, divisões válidas dos métodos e
acumulados consistentes. O resultado soma os contadores e informa frames,
activeFrames, drawFrames, lastVirtualNs e complete. Um ensaio sem desenhos pode
ser válido para inicialização. Confira drawFrames ao avaliar renderização.

Para parada gerenciada sem saída normal, `--partial` aceita a ausência de
`end` e indica complete=false. O validador continua recusando registros
truncados, limites e linhas após o fechamento. Guarde o arquivo original.

O teste independente usa GCC e pthreads em Linux. Defina HELWORKS_SWEET_TEMP,
TEMP, TMP e TMPDIR com a reserva privada validada do Sweet Storage e execute
`python3 -B tools/harness/tuning/trace/test_trace.py -v`. Ele compila dois
arquivos C mínimos com as inserções reais, sem iniciar o xemu.
