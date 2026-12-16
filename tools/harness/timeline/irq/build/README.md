# Compilação isolada de IRQ para o Xbox

O destino de cada execução é uma pasta inédita `builds/helengine-xbox/xbox/harness/timeline/irq-host-rN`. O build se recusa a substituir uma revisão existente. Os fontes usados são os do xemu v0.8.136 com a pilha 0027 original. A única transformação adicional no emulador vem de `timeline/irq/diagnostic.py` para a revisão 1 e de `timeline/irq/apply.py` a partir da revisão 2. A pilha de tuning e o patch de I/O não são aplicados.

No Windows com Docker Linux e Python 3.11+, reserve uma pasta própria no Sweet Storage. Copie para essa pasta as três entradas originais de 0027 cujos hashes estão em `archives.sha256`. São os arquivos sources.tgz, cache.tgz e rust.tgz obtidos pela receita de coleta de `tuning/build/setup.py`. A coleta de outro tar pode mudar os metadados e requer nova revisão da origem antes de alterar hashes. A imagem Docker é a mesma do candidato de Timeline, fixada por digest em setup.py.

A partir da raiz de helengine-xbox, use a revisão correspondente ao código de IRQ em análise.

```powershell
python -B tools/harness/timeline/irq/build/setup.py $Lease --revision $Revision
python -B tools/harness/timeline/irq/build/verify.py "../builds/helengine-xbox/xbox/harness/timeline/irq-host-r$Revision"
```

O contêiner usa no máximo quatro CPUs, 10 GiB, diretórios privados em memória e nenhuma rede. A verificação inicial confere os recibos de SaveLoad e Replay em prerequisites-20261216 e o manifesto de candidate-20261216-r1. O script produz um diff 0028, reaplica o diff em uma cópia dos arquivos originais e compara os bytes. A receita recompila o host e o MCP comum com a nova identidade e mantém a ponte de referência. Em seguida aplica a mesma candidate.diff da Timeline sobre o servidor, executa os testes Rust filtrados por timeline e grava o segundo MCP com seu próprio recibo em `candidate/build.json`. Os pinos das provas originais registram a origem do experimento. Cada novo host ainda precisa de validação em execução.

A revisão r1 registra o diagnóstico XBIRQ para o piloto de checkpoints. A revisão r2 parte novamente de 0027 e cancela o temporizador de VBlank anterior do NV2A ao carregar o snapshot, antes da restauração do temporizador salvo. Cada revisão tem uma pilha independente. A etiqueta 0028 é local a este experimento. Para identificar a revisão use os hashes completos de stack, xemu e MCP validados por verify.py. A receita não inicia o emulador.
