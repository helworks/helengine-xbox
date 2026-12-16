# Revisão offline do Timeline do Xbox original

O auditor recebe uma gravação definitiva de `../candidate/native.py` com
`--full` e os mesmos parâmetros usados para autorizar a coleta. Só aceita uma
geração do candidato com a cena Replay e os SHA-256 externos dos recibos
aprovados de Save/load e Replay. O piloto `admissionOnly` não serve como fonte.

No Windows, a partir de `helengine-xbox`, use Python 3.11+, Pillow, Node.js,
FFmpeg com libx264, libx264rgb e libx265, e FFprobe. Mantenha `ROOT` e
`PUBLIC` fora do site. Aponte `HELWORKS_SWEET_TEMP` para a sua reserva
vigente do Sweet Storage. Os caminhos de build, mídia e recibos devem
continuar acessíveis para a revisão. Os valores das variáveis abaixo vêm
da gravação privada e das aprovações externas descritas em
[../candidate/README.md](../candidate/README.md).

```powershell
$proof = 'tools/harness/timeline/proof/timeline_proof.py'
$common = @('--root', $ROOT, '--run-id', $RUN_ID, '--arm', $ARM, '--origin', $ORIGIN,
            '--proofs', $PROOFS, '--save-pin', $SAVE_PIN, '--replay-pin', $REPLAY_PIN,
            '--server', $SERVER, '--server-pin', $SERVER_PIN, '--disc', $DISC,
            '--sha256', $ISO_SHA256, '--xbe', $XBE, '--replay-root', $REPLAY_ROOT,
            '--irq-host', $IRQ_HOST, '--host-pin', $HOST_PIN, '--stack-pin', $STACK_PIN,
            '--build-pin', $BUILD_PIN,
            '--save-compat', $SAVE_COMPAT, '--save-compat-pin', $SAVE_COMPAT_PIN,
            '--replay-compat', $REPLAY_COMPAT, '--replay-compat-pin', $REPLAY_COMPAT_PIN)
python -B $proof build $PUBLIC @common
python -B $proof review $PUBLIC @common
```

Use os SHA-256 de Save/load e Replay aprovados com a pilha 0027.
`REPLAY_ROOT` contém os diários originais de gravação e reprodução. A
política fixa esses dois recibos, o xemu 0028 r2, a pilha de patches, a
ponte, o servidor candidato e seu `build.json`. Para `SAVE_COMPAT` e
`REPLAY_COMPAT`, forneça `saveload-compat.json` e `comparison.json` com os
respectivos SHA-256 obtidos das revisões independentes em `../compat`.
Esses ensaios verificam a compatibilidade da r2 com cargas sucessivas,
recusa em outra geração e 33 observações de Replay. Os dois recibos
originais continuam necessários.

Ambas as operações chamam a revisão nativa completa em memória. O auditor
reconstrói os eventos do diário, compara `native-full.json`, identifica a cena
por código, PC e contador e valida os 73 registros de estado. O SHA-256 dos
fontes do produtor e o da política ficam no recibo privado. O build exige
pastas novas para `ROOT/bundle` e `PUBLIC`. Guarde a gravação inteira, os
artefatos de build e os recibos originais para repetir a revisão. A revisão
confere os bytes dos documentos, decodifica o master e recodifica os clipes
na reserva temporária. Publicar é uma operação separada.

## O que aparece no vídeo

A posição é relativa à cena congelada em `origin`. O vídeo mostra uma
captura de 640 × 480 por observação a dez imagens por segundo, sem som.
O tempo de inicialização e o custo dos comandos ficam fora do vídeo.
As verificações de entrada anteriores ao quadro zero são indicadas no início.
A execução tem 111 capturas em 11,1 segundos e 24 observações de RAM.

- Grava 72 avanços com A, B e X e cria checkpoints em 0, 24, 48 e 72.
  Retoma a gravação em 48 após voltar ao fim.
- Salta para 12, 36, 12, 48, 23, 24, 25, 24, 60, 72 e 0. Cada chegada deve
  coincidir com o estado original, incluindo memória, registradores,
  relógio, cena e continuação da APU, além dos pixels RGB. A sequência
  reexecutada usa o checkpoint anterior mais próximo ou o próprio destino.
- Confere duas recusas sem alteração de estado, uma busca além do fim e
  um avanço fora da última posição gravada. Verifica a remoção dos
  checkpoints ao encerrar a gravação.
- Após encerrar, avança 24 quadros trocando A por B. Exige alteração da RAM
  e do digest da cena. Esse controle não induz divergência interna durante
  um salto. A detecção de `TIMELINE.SEEK.DIVERGE.1`, a troca de geração e a
  limpeza após falha exigem testes específicos do servidor.

## Limitação da pilha 0027 e correção isolada 0028 r2

A execução completa com xemu 0027 falhou por IRQ mesmo com o intervalo
de 36 quadros que havia funcionado no piloto. Nos pilotos com
intervalo de 24, uma nova restauração após chegar exatamente ao checkpoint
24 apresentou duas falhas. Na sequência 24 → 60, a CPU e a RAM divergiram
no quadro 49. Na sequência 24 → 25, uma asserção de IRQ em `pci.c` abortou
o emulador.

A prova exige o candidato isolado `irq-host-r2` da pilha 0028. Durante a
carga de um snapshot, a correção desarma o temporizador de vblank da GPU
da execução anterior. A restauração recupera o prazo e a fase salvos.
As asserções do barramento PCI e as verificações de CPU, RAM e imagem
permanecem ativas. A sequência inclui os dois saltos que falharam com
0027. Veja o [diagnóstico e a alteração aplicada](../irq/README.md).

A projeção do site valida os quatro grupos `record`, `seekBoth`, `stateMatch`
e `resume`. Apenas os clipes HEVC e H.264, o manifesto, o recibo resumido e a
timeline pública vão para a pasta de entrega. Nenhum emulador é iniciado
pelo auditor. Execute `python -B tools/harness/timeline/proof/test_proof.py`
com a reserva configurada para verificar mídia sintética e casos de adulteração.
