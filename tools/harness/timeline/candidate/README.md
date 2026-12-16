# Candidato privado de Timeline do Xbox original

O build, a gravação e a revisão começam pela mesma verificação de Save/load e
Replay. Obtenha de cada prova aprovada o SHA-256 do recibo público revisado.
O digest fornecido externamente é a referência de confiança. O preflight
confere o vínculo com os bytes do recibo completo, a plataforma, a feature,
o identificador da execução, singleRun, captura, contagem e cada verificação
individual. Não há opção de ignorar o preflight.

Na reserva do Sweet Storage, organizar cópias dos quatro arquivos sem alterar
nenhum byte. Cada subdiretório de PROOFS recebe `receipt.json` público e
`receipt-full.json` privado. Usar os nomes `saveLoad` e `restartReplay`.
Para Save/load, o arquivo privado original é `bundle/receipt.json`.
Preservar os originais com os demais artefatos das provas.

## Compilação após aprovação

A partir de helengine-xbox, em PowerShell com Docker Linux e a imagem já em
cache, usar uma reserva própria LEASE e o arquivo RUST_ARCHIVE somente leitura
de `tuning/build/setup.py` da pilha 0027. O SHA-256 do arquivo usado para
identificar as âncoras está em `build.py`. Um novo tar do mesmo diretório
pode ter bytes diferentes e requer revisão própria.

```powershell
python -B tools/harness/timeline/candidate/build.py $LEASE --archive $RUST_ARCHIVE --proofs $PROOFS --save-pin $SAVE_PIN --replay-pin $REPLAY_PIN
```

O contêiner privado usa quatro CPUs e limite de 10 GiB, sem rede ou acesso
ao checkout de referência. Somente a pasta nova `timeline-server` da reserva
é montada para escrita no host. A extração e o cache Cargo ficam no tmpfs
do contêiner e expiram com ele. A etapa interna repete a validação dos
recibos antes de extrair o arquivo. Ela exige d1d301c50dc96e7478019b0605a7b956d0dd5779,
a soma concatenada dos 27 patches e hashes exatos dos dois fontes alterados.

Seguindo o precedente PSP 99fb1b0, a transformação retira apenas a exceção
`xemu.timeline.replay-blocked` e muda somente a posição do Xbox no teste
`timeline_blocked_adapters`. A regra `xemu.state-load.same-generation-only`
e a indisponibilidade da PS3 permanecem. Roda o filtro de testes Rust
`timeline` e compila apenas o binário MCP na etapa de build. Confira
`candidate.diff`, `test.log`, `build.log` e `build.json`. Fixe o SHA-256 do
MCP revisado como SERVER_PIN. Preserve a pasta do candidato junto aos
artefatos privados antes de vencer a reserva. Nenhum binário é promovido.

## Piloto dos métodos do servidor

O WSL deve enxergar os mesmos arquivos por caminhos Linux. Use o runtime
privado de `tools/harness/runtime/run.sh` e a ISO aprovada de Replay com
XBE, PE e mapa correspondentes. O preflight compara os hashes do host,
da ISO e do XBE com o subject do recibo completo de Replay. A primeira
parada precisa coincidir com o firstFrame desse mesmo recibo.
ARM precede a primeira chamada do Update
da cena e ORIGIN é o ponto neutro já observado na qualificação de Replay.
SERVER aponta para `timeline-server`. ROOT deve ser uma pasta nova de ensaio
na reserva. Execute no diretório helengine-xbox.

```bash
native=tools/harness/timeline/candidate/native.py
args=(--proofs "$PROOFS" --save-pin "$SAVE_PIN" --replay-pin "$REPLAY_PIN"
      --server "$SERVER" --server-pin "$SERVER_PIN" --root "$ROOT"
      --disc "$ISO" --sha256 "$ISO_SHA" --xbe "$XBE" --arm "$ARM" --origin "$ORIGIN")
bash tools/harness/runtime/run.sh -- "$native" record "${args[@]}"
python3 -B "$native" review "${args[@]}"
```

A revisão exige Pillow e pode ocorrer em Windows com os caminhos equivalentes.
O coletor usa uma instância privada do módulo xboxsession e mantém a
ponte original. O processo do piloto seleciona o novo MCP apenas
após conferir seu hash. A revisão lê o diário e as evidências em disco.
Não reabre snapshots de outra geração.

O piloto histórico de 0027 verifica os quatro métodos anunciados e o contrato ativo. Começa
no quadro relativo zero, segura e solta A, B e X por 12 quadros cada fase,
cria checkpoints a cada 36 e busca 12, 24, 12, 48, 35, 37, 36, 60, 72 e 0.
A gravação é estendida de 48 a 72 após um salto. Os controles negativos
cobrem busca além do fim, avanço longe da cauda e B no lugar de A após
encerrar a timeline. Os hashes de registradores e da janela de RAM são
recalculados a partir das observações do cliente. A continuação da APU,
o estado da cena e a posição do emulador também precisam coincidir.
São três snapshots internos, dez cargas e 24 observações de 64 MiB
(1.536 MiB antes da compressão), incluindo uma observação de diagnóstico no
quadro 49. Só para timeline_seek, o cliente privado espera até 600 segundos
para permitir a revisão de todos os digests pelo servidor. Nenhuma chamada
é repetida automaticamente. Nenhum timeout equivale a sucesso.

### Limite conhecido no xemu 0027

O perfil é específico da cena e da origem 710.
Com intervalo 24, a sequência de saltos 24 → 60 produziu divergência no
quadro relativo 49, ao reexecutar a partir de 48. Os registradores e os
64 MiB de RAM divergiram. Os endereços de instrução esperado e observado
foram 0x2c3e78 e 0x80014406. Em outro piloto, o salto de 24 para 25,
recarregando o checkpoint 24, provocou a asserção de IRQ em
`hw/pci/pci.c:605` e a perda da geração. Esses resultados impedem
aprovar o host original. O piloto de 36 passou nos dez saltos, mas a
coleta completa divergiu em RAM e CPU no quadro 37 ao buscar 48. No
contador de interrupções em 0x35c14 o incremento foi de 17.662 contra
22 na gravação. O piloto isolado de 36 não demonstra estabilidade.

### Candidato 0028

O host de diagnóstico irq-host-r1 registrou dupla contagem da IRQ 10
durante a carga. O patch `0028-helworks-irq.patch` de irq-host-r2 retira
o timer de vblank da NV2A da execução anterior durante
`RESET_TYPE_SNAPSHOT_LOAD`. A restauração da NV2A reinstala a fase e o
prazo do próprio snapshot. A correção fica no host privado. Os builds,
patches e recibos de 0027 permanecem como referências históricas.

O piloto privado de IRQ acrescenta aos argumentos de record e review
`--irq-host "$IRQ" --host-pin "$HOST_PIN" --stack-pin "$STACK_PIN" --build-pin "$BUILD_PIN" --replay-root "$REPLAY"`.
IRQ contém xemu e emucap-xemu-build.json. SERVER aponta para o subdiretório
candidate de IRQ. BUILD_PIN identifica o build.json desse candidato.
REPLAY é a pasta privada da execução aprovada, contendo record e replay.
Os hashes dos dois eventos JSONL são conferidos contra o recibo completo.
O piloto exige igualdade da RAM, registradores, relógios e estado da cena
com essas duas referências na origem e a cada 12 quadros até 72.
O intervalo é 24, com checkpoints 0, 24, 48, 72. Os saltos são
12 → 36 → 12 → 48 antes de estender a gravação e
23 → 24 → 25 → 24 → 60 → 72 → 0 depois da extensão. O roteiro testa as
duas sequências de carga problemáticas e preserva o log do xemu na pasta
privada antes do encerramento. O piloto 6 de irq-host-r2 passou nessa
sequência, com 25 amostras de 64 MiB e reprodução offline dos registros.

## Passagem do piloto à prova

`native-trial.json` é marcado `admissionOnly`. Os PNGs são amostras
dos pontos observados. Não constituem o master de vídeo de uma execução
completa. Não reutilizar o ensaio como prova. Antes de uma nova gravação
definitiva, revisar as respostas reais e fixar política, roteiro, revisão
do produtor, cena e hashes. Aplicar o padrão de
`docs/codex/platform-resume/psp-timeline/producer` às verificações do Xbox.

O modo completo exige os hashes exatos de irq-host-r2, do build do MCP
candidato e da ponte original, fixados em `irq.py`. Exige também revisões
independentes de compatibilidade no mesmo candidato. `../compat/saveload.py`
produz saveload-compat.json com quatro continuações, cargas consecutivas e
recusa de outra geração. `../compat/replay.py` produz comparison.json com
415 frames e 33 estados da cena. Use os hashes externos dos dois documentos
privados revisados em compat-saveload-r2-b e compat-replay-r2, preservando
os quatro recibos originais de PROOFS. O primeiro ensaio de compatibilidade
de Save/load falhou no encerramento da segunda geração e foi descartado.
O preflight confere os hashes aprovados em `irq.py` e os 33 estados de
Replay contra ambos os diários históricos.

Usar os mesmos argumentos do piloto de IRQ, trocando ROOT por uma pasta nova
permanente de evidências privadas e acrescentando a record e review

```bash
--full --run-id "$RUN_ID" \
--save-compat "$SAVE_CHECK" --save-compat-pin "$SAVE_CHECK_SHA" \
--replay-compat "$REPLAY_CHECK" --replay-compat-pin "$REPLAY_CHECK_SHA"
```

O nome final da pasta tem de coincidir com RUN_ID.
A gravação gera `native-full.json`. O revisor reconstrói o objeto em memória
com `native.run(native.parse(["review", ...]))`. O arquivo só é aceito se
os bytes corresponderem integralmente ao objeto reconstruído.

* O modo completo divide as seis pressões e solturas em 72 avanços
  unitários e mantém os saltos 23 e 25 ao redor do checkpoint 24.
  O servidor conserva um digest completo em cada avanço unitário. O cliente
  compara 24 observações independentes de RAM, registradores e estado do jogo.
  A execução de controle depois de timeline_end dura 24 vblanks. A captura
  inclui 111 imagens em ordem, uma por operação do roteiro, incluindo
  as chegadas dos onze saltos e as duas recusas. A apresentação a 10 fps
  dura 11,1 segundos. Não são capturados o boot, o tempo de espera do host
  ou os quadros internos reexecutados pelo servidor dentro de um salto.
* O roteiro verifica a extensão após um salto ao final. As recusas
  testadas são destino além do fim e avanço longe da cauda. A troca de
  A por B é um controle negativo de conteúdo. A detecção de divergência
  interna do servidor, o tratamento de estados corrompidos e a limpeza
  em falha precisam de ensaios independentes.
* Revisar os dez requisitos de `execution.timeline-seek` e os quatro
  grupos do site (record, seekBoth, stateMatch, resume). Validar o pacote
  contra a política revisada com `validateRunBundle` e o verificador de
  timelines do site. Arquivar os registros privados. O candidato não
  escreve recibos de aprovação, não publica e não altera o site.

Para a execução `xbox-timeline-20261216-r2`, a revisão do pacote confirmou
20 de 20 verificações. Os artefatos privados ficam na árvore de builds do
Xbox sob `xbox/harness/timeline`. Consulte [o auditor](../proof/README.md)
para reproduzir a verificação. A qualificação cobre a rota observada no
candidato isolado e preserva a restrição de carga na mesma geração.

Os testes de `test_gate.py` e `test_irq.py` usam apenas objetos sintéticos em memória.
Não executam o candidato, não aplicam a transformação e não iniciam xemu.
