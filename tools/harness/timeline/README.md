# Xbox original · Timeline

A prova `xbox-timeline-20261216-r2` usa os quatro métodos nativos no
candidato privado 0028 r2. A revisão offline confirmou as 20 verificações,
11 saltos e 111 capturas numa geração. Veja o [roteiro do candidato](candidate/README.md)
e o [auditor do pacote](proof/README.md). A aprovação se limita à cena
e à sequência registradas no candidato. O xemu 0027 falhou nos perfis de
24 e 36 quadros e continua fora dessa qualificação.

## Ensaio histórico do cliente

O catálogo de contratos v3 em `docs/codex/platform-resume/proof-shared-inputs`
define `execution.timeline-seek` pela rota debug e pelos métodos
`timeline_start`, `timeline_advance`, `timeline_seek` e `timeline_end`.
A exceção `xemu.timeline.replay-blocked` declara o composto ausente para
`xemu-rust-qmp-gdb` em Xbox. O relatório `docs/codex/emucap-server-c2/RELATORIO.md`
mantém o bloqueio no candidato d1d301c. Sempre conferir o contrato do
binário efetivamente testado. O checkout antigo em `reference/emucap`
não identifica o candidato vigente.

O validador do site em `helworks.github.io/tools/unlock.mjs` exige a
coluna anterior `restartReplay` desbloqueada e rejeita ensaios marcados com
`admissionOnly`. Ele verifica a forma do pacote e deixa a qualificação para
a revisão. A prova de GameCube usa o composto do servidor. Não encontrei
autorização para substituir esse contrato por um cliente. Este ensaio
produz apenas `admission.json` privado, sem vídeo, manifesto público ou
recibo de conclusão. Não remover a marca de ensaio.

## Execução local

Use o build de Replay da cena Harness com seu XBE, `main.exe`, `main.map`
e ISO. Fixe o SHA-256 da ISO e os quadros absolutos ARM e ORIGIN a partir
do piloto de Replay. ARM deve anteceder o primeiro Update da cena e
ORIGIN deve ser um quadro neutro depois dele. Use o runtime privado
0027 de `runtime/xboxsession.py`, sem ajustes de clock ou RAM. O 0026
não restaura o contador de vblank. A partir de helengine-xbox, no WSL,
com HELWORKS_SWEET_TEMP apontando para a reserva preparada e ROOT para
uma pasta nova de evidências privadas dentro dela, execute

```bash
script=tools/harness/timeline/experiment.py
args=(--root "$ROOT" --disc "$ISO" --sha256 "$SHA" --xbe "$XBE" --arm "$ARM" --origin "$ORIGIN")
bash tools/harness/runtime/run.sh -- "$script" record "${args[@]}"
python3 -B "$script" review "${args[@]}"
python3 -B tools/harness/timeline/test_timeline.py
```

O revisor usa o diário de MCP preservado e os arquivos nos caminhos
originais. Não conecta ao emulador. Consome as chamadas na ordem,
confere a geração até o stop e reconstrói as observações e o relatório.
Os hashes detectam alterações relativas às evidências preservadas.
Eles não autenticam quem as produziu. Guarde os arquivos privadamente.
O estado contém caminhos e dados de EEPROM.

## Escopo e custo

* Uma geração de xemu, com identidade da cena verificada por breakpoint
  e bytes do XBE. Cada ponto observa contagem de instruções, tempo virtual,
  quadro congelado, registradores, 64 MiB de RAM física, estado da cena e
  continuação APU. A época de parada é conferida dentro da leitura e pode
  mudar depois de um salto.
* O cliente grava pares de pressão e soltura de A, B, X e Y por 12
  quadros cada fase. Os pontos relativos são 0, 24, 48, 72 e 96. Os saves
  ocorrem em 0 e 48. Saltos para 24, 72, 48, 24, 96 e 0 usam o último save
  anterior ou igual e repetem as entradas até o ponto. A execução continua
  após o salto para 48, estende o final e testa B no lugar de A após
  voltar à origem. Não há busca arbitrária entre os pontos verificados.
* Cada save referencia um snapshot interno no HDD QCOW2 daquela geração.
  As verificações incluem caminho e nó do HDD, tag única, modelo inicial,
  EEPROM, disco, vínculo do servidor, CPU e quadro de retorno. A revisão
  posterior verifica o contêiner e os recibos. O HDD privado desaparece
  ao encerrar a geração e seus setores não são comparados externamente.
* O roteiro faz duas gravações, seis cargas, 21 leituras completas de RAM
  e 21.504 RPC de páginas de 64 KiB. São 1.344 MiB antes da compressão,
  mais diário, cópia do HDD e snapshots. O tempo de execução e o uso real
  de disco dependem do piloto. Os testes offline usam uma máquina sintética.

## Candidato após aprovação de Save/load e Replay

1. Conferir os pacotes revisados de Xbox nas duas colunas, inclusive
   identidade da mídia, singleRun, controles negativos e captura. Fixar a
   revisão real do servidor com o adaptador 0027 e a correção d1d301c de
   substituição de timeline. Preservar o binário e o catálogo anteriores.
2. Seguir o precedente do PSP em 99fb1b0. Em uma cópia isolada de emucap
   remover somente a entrada `xemu.timeline.replay-blocked` de
   `contracts/exceptions.json`. Em `contracts_tests::timeline_blocked_adapters`
   mover o par `("xemu-rust-qmp-gdb", "xbox")` para a lista que exige
   ausência da exceção. Manter `xemu.state-load.same-generation-only` e
   bloqueios de outros adaptadores.
3. Usar CARGO_TARGET_DIR e TMPDIR privados na reserva. Rodar na base e
   no candidato `cargo test --locked --release --no-fail-fast`, comparar
   resultados por teste e exigir aprovação dos testes de Timeline.
   Compilar `cargo build --locked --release --bin emucap-mcp`. O precedente
   usou 2 CPUs e 6 GiB sem swap. Nunca reutilizar target/release de outros
   processos. Calcular SHA-256 dos fontes, contratos e executáveis. Adotar
   pins próprios para o candidato sem invalidar os de Replay.
4. Sondar em uma geração fria com disco privado. Confirmar catálogo
   validado, ausência da exceção, métodos anunciados, memória em lote,
   chaves de snapshot e parada em fronteira. Via debug com revisão de
   capacidade atual, iniciar intervalo 30, avançar 60, saltar para 29,
   30 e 31, repetir 29 e encerrar. Verificar os campos e os custos reais
   das respostas antes de fixar o produtor público. Se a máquina for
   recusada por outra capacidade, corrigir a causa no servidor ou adaptador.
   Nunca simular suporte com este cliente.
5. No produtor do servidor, cobrir avanços e repetição, saltos antes,
   sobre e depois do checkpoint, controle negativo, retomada, divergência,
   rejeições sem mutação e limpeza. Conferir os dez requisitos do catálogo,
   registrar capturas na mesma geração e validar o pacote do site segundo
   `tools/proof-timeline.md`. Incluir no orçamento os digests extras do
   servidor e snapshots internos retidos até o stop. A remoção dos arquivos
   externos por timeline_end não libera por si só esses snapshots.
