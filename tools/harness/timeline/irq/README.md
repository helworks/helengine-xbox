# Xbox · interrupção da GPU ao restaurar um checkpoint

O piloto 2 de Timeline divergiu no primeiro quadro emulado após o salto
de 24 para 60, que carrega o checkpoint 48. O tempo virtual e o número
de instruções coincidiram nas duas execuções de F49. A pilha da CPU na
execução divergente continha o retorno de `libpbkit:pbkit.obj _ISR@8`
em 0x2cc798. O contador de interrupções do kernel em 0x35c14 avançou
18 281 vezes nesse quadro. Na execução gravada avançou 22. Houve
diferenças em 43 páginas de RAM. O controlador USB havia recebido X
e completado a transferência nas duas execuções, mas o convidado deixou
o ponteiro OHCI DoneHead pendente durante a tempestade de interrupções.

O piloto 3 também falhou ao restaurar novamente o checkpoint 24, desta
vez na asserção de `pcibus_reset_hold` que exige todas as linhas zeradas
após o reset dos dispositivos.

## Evidência da linha PCI

O piloto 5 usou a revisão de diagnóstico r1 de `diagnostic.py`. O log
privado de xemu tem SHA-256
`f5f555082a84b452b83fde33d271153e5d6ae41f068dd64ad5223dd38df1a129`.
O salto de 12 para 36 carrega o checkpoint 24 e divergiu em F25.
Após um reset com todas as linhas zeradas, a sequência observada foi

```text
XBIRQ load 0 0 0 0 0 0 0 0 0 0 1 0
XBIRQ delta line=10 change=1 count=2
XBIRQ load nv2a pin=0 from=1 to=1 disabled=0
```

A linha 10 do barramento raiz é a rota AGP → PIRQC → IRQ3 em
`hw/xbox/xbox_pci.c`. O barramento já havia restaurado o nível ativo
quando chegou uma segunda subida antes de restaurar o pino do NV2A.
O dispositivo restaura um pino ativo. Ao baixar esse único pino, a
contagem do barramento fica em 1 e o PIC continua recebendo a interrupção.

## Revisão r2

O relógio virtual restaurado pode ultrapassar o prazo de vblank da
execução anterior antes da leitura de `vmstate_nv2a_vblank`. A função
`nv2a_lock_fifo` libera o BQL ao esperar a thread da GPU. O escalonador
TCG em `accel/tcg/tcg-accel-ops-rr.c` pode habilitar o relógio virtual
mesmo antes de verificar se a CPU pode executar. O diagnóstico r1 mede
a subida duplicada no barramento, sem identificar diretamente o callback.

`apply.py` desarma o temporizador de vblank da execução anterior
em `nv2a_reset_hold` somente durante `RESET_TYPE_SNAPSHOT_LOAD`.
O carregador existente recupera o prazo e a fase salvos. O reset frio,
os contadores PCI, as asserções, o formato do snapshot e as verificações
de RAM e registradores permanecem intactos. A revisão usa a base 0027
limpa, sem o registro de diagnóstico da r1.

## Verificação

Consulte [a receita isolada](build/README.md). No WSL, com uma reserva
própria do Sweet Storage em `HELWORKS_SWEET_TEMP`, execute nesta pasta

```sh
python3 -B test_irq.py "$XEMU_0027"
python3 -B storm.py "$PILOT2"
```

O primeiro comando verifica os hashes da base e compila o handler de
reset real em um modelo C pequeno com um prazo vencido entre os dois
decodificadores. O controle reproduz a contagem residual e a r2 passa
quatro restaurações. O segundo lê os artefatos privados originais e
confere os offsets específicos desta imagem. Para validar a execução
real é necessário repetir os saltos com a mesma sequência de inputs,
os mesmos checkpoints e todos os digests do servidor.

## Regressão privada

O piloto 6 usou a pilha r2
`738a5222ff0b995b244dd1b9b205a75d5f2396c4e5892efe2041fd0890481eb1`.
A carga de 24 para alcançar 36 terminou com sucesso. A sequência de
saltos 23 → 24 → 25 → 24 → 60 passou, inclusive as duas cargas
consecutivas de 24 e a carga de 48 para alcançar 60. De 24 a 25
o contador avançou 22. Em F60 a RAM após o salto coincidiu com a
gravada. O encerramento removeu os quatro checkpoints. O SHA-256 do
`native-trial.json` privado é
`73e8aff78cde6c6e1488da5b36b9495de1c65776ec7f57456a164fd35a04006f`.
Esse ensaio cobre a regressão com intervalo de 24 quadros. A qualificação
completa de Timeline e a aprovação da nova pilha são separadas.
