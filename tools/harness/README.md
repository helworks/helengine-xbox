# Xbox Demo Disc harness

A prova executa o Demo Disc em xemu. Os builds de desenvolvimento incluem o par Code, o Replay e sondas de hardware. O Console Code usa quatro partidas do zero e coleta os quadros internos por MCP em um Xvfb isolado. O ambiente WSL não compartilha a rede do desktop, não monta som e usa um disco privado por lançamento.

## Preparação

1. Siga [prepare](prepare/README.md) para gerar os dois projetos do menu, depois [iteration](iteration/README.md) para criar o kit nativo e [disc](disc/README.md) para empacotar a XISO.
2. Configure HELWORKS_SWEET_TEMP com uma reserva privada ativa, e TMP, TEMP e TMPDIR no mesmo local. Use o caminho absoluto Windows ou sua representação /mnt/c/sweet-temp no WSL. Execute os comandos na raiz de helengine-xbox. Os arquivos de firmware e as ferramentas compiladas permanecem privados, fora do Git.
3. Com o conteúdo listado em runtime/runtime.sha256 sob xbox/ na reserva, use bash tools/harness/runtime/run.sh --check no WSL Ubuntu 24.04. A pasta deps precisa dos links simbólicos Linux das bibliotecas. O launcher também aceita a base privada já preparada no diretório de builds.

### Base compactada

Quando a reserva não contém xbox/, o runtime lê ../builds/helengine-xbox/xbox/harness/runtime. A pasta candidate mantém os executáveis e o manifesto verificados. A pasta fw mantém os três arquivos de firmware e o disco xbox_hdd.qcow2.gz. O arquivo deps.tar guarda a árvore deps e os links. O hash do tar é conferido antes da extração. Descompacte apenas a cópia privada em tmpfs. Após a descompactação o launcher valida os mesmos hashes da reserva original. Cada sessão precisa de uma nova cópia gravável do HD. Os scripts de display usam o pacote Xvfb compartilhado em builds/helengine-n64/code-runtime-20261216/deps e verificam display.sha256.

## Iteração a partir de C#

~~~powershell
py -3.11 -B tools/harness/iteration/replay.py --run loop1 A B position minus gain-9 A
py -3.11 -B tools/harness/iteration/compare_cold.py loop1 controls1
py -3.11 -B tools/harness/iteration/compare_cold.py loop1 controls1 --offline
~~~

Use nomes inéditos para cada conjunto. O modo --stdin recebe por linha uma variante ou diretório de HarnessSceneComponent.cs e HarnessState.cs. O conversor e o kit nativo continuam ativos. Alterações da interface precisam de outro kit. O modo rápido usa as imagens aprovadas como referência. Com o menu já percorrido, a prévia guarda o estado em F1840, imediatamente antes de Update, e lê o resultado em F1854. A prova pública segue até F2130.

O filtro compara a XISO inteira e o XBE. Para a mesma disposição de código, os únicos valores aceitos são fatores 3, 5 ou 9 com sua constante correspondente, revisão aritmética +1 ou -1 e posição horizontal de 8 ou 24 pixels. Diferenças fora desses campos exigem uma partida nova e símbolos. O depurador reescreve a instrução mesmo no retorno à versão base, pois restaurar apenas a RAM deixou um bloco x86 traduzido com o multiplicador antigo no primeiro teste A/B/A. A execução defeituosa foi rejeitada. O teste de consistência inclui os 16 registradores na entrada e na observação final, tick, ganho, resultado e SHA-256 da imagem.

[Medições](iteration/measurements.json) em 16/12/2026 com outros builds simultâneos. Nas primeiras 12 alternâncias validadas, a mediana da edição até a XISO foi 1,02 s e até o resultado foi 3,70 s. O pior tempo foi 4,52 s. A preparação de 65,28 s e a partida inicial de 112,93 s ficam separadas. Uma medição posterior com a base compactada levou 21,00 s de preparação e 99,37 s para o primeiro resultado. As nove execuções mistas de cinco programas coincidiram com os controles. As oito alterações tiveram mediana de 4,91 s e máximo de 7,32 s.

## Evidência

- [Save/load](saveload/README.md) teve 38 verificações. A restauração é da mesma sessão. A prova também exige a recusa após reiniciar o processo.
- [Replay](replay/README.md) teve 100 verificações com 16 botões e 33 pontos de estado idênticos. Os 415 quadros coincidiram pixel a pixel na reprodução. Os controles de botão trocado e de entrada atrasada produziram diferenças.
- [Code](proof/README.md) teve 43 verificações em quatro partidas. Em cada trecho de 436 quadros a imagem final mostra o tick 95 com resultados 286 e 476. Em F2130 a memória já registrava o tick 97 e os resultados 292 e 486.
- [Timeline](timeline/candidate/README.md) passou nas 20 verificações do [auditor](timeline/proof/README.md). A captura registra os quadros relativos de 0 a 72. Foram 11 saltos com checkpoints em 0, 24, 48 e 72, seguidos por um controle com outra entrada. Os saltos conferem 64 MiB de RAM, registradores, estado da cena e imagem.

A Timeline usa uma cópia isolada do servidor MCP e o xemu 0028 r2. O xemu 0027 divergiu ao restaurar checkpoints, inclusive na tentativa com intervalo de 36 quadros. A [correção da IRQ](timeline/irq/README.md) desarma o temporizador de VBlank anterior durante a carga do snapshot. Os demais fluxos mantêm seus binários originais. Antes da gravação, a revisão exigiu os recibos aprovados de Save/load e Replay e repetiu os testes de compatibilidade na versão corrigida. As 415 imagens e os 33 pontos do Replay coincidiram. No teste de Save/load, a primeira tentativa falhou ao registrar o encerramento do segundo processo. A nova execução passou nas duas sessões e recusou a carga de outra geração. Os resultados de compatibilidade ficam separados das provas originais.

## Ensaios de hardware

Os [perfis](tuning/trials/README.md) instrumentam uma versão separada de xemu. O primeiro desenho da NV2A passou de F41 para F6 com a CPU a 800%. O [tracer](tuning/trace/README.md) mede a atividade gráfica. O ajuste de GPU controla o [PTIMER](tuning/ptimer/README.md). O teste de entrada leu o contador quatro vezes por geração e mediu 80 vezes a frequência no perfil de 8000%. Esse fator não mede o desempenho de rasterização.

Há seleção de [64 e 128 MiB](tuning/ram/README.md). Com o firmware desta máquina, o kernel informou 64 MiB nos dois perfis. As estimativas de leitura e gravação no HD e de leitura e busca no DVD são verificadas em relógio simulado. Os ensaios de carregamento não permitem inferir vazão do disco físico.
