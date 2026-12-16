# RAM do Xbox original

## Host

Aplique `python3 -B apply.py PATH_XEMU` uma vez sobre a cópia de compilação de xemu
fc24584ce88f0915ad7f04775bb7712c2e3f49ee com EmuCap até 0027.
Sem `HELWORKS_XBOX_RAM`, a escolha vem de `sys.mem_limit` no TOML.
Os únicos valores explícitos aceitos são `64` e `128`, em MiB. O seletor
usa a mesma opção de máquina que o xemu fornece a `-m`, sem persistir
mudanças de configuração. Use um processo novo a cada troca de tamanho.

Com a variável definida, confira em stderr a linha com prefixo
`HELWORKS_XBOX_RAM ` e JSON com `event=active`, `mib` e `bytes`.
A linha só sai depois de comparar o tamanho da região mapeada no endereço
físico zero com o tamanho da máquina e a opção solicitada.
Essa leitura confirma o mapeamento do host. O firmware e o kernel do
Xbox ainda determinam a quantidade de RAM disponível para o jogo.
A configuração nativa termina em 128 MiB. Não há paginação adicional
nem alteração da faixa física exposta pela ponte de depuração.

## Sonda do jogo

Com a reserva Sweet Storage válida em `HELWORKS_SWEET_TEMP`, kit A e
modelo de disco disponíveis, execute `python -B build.py` no Windows.
O compilador usa o SDK nxdk local do projeto e compila uma unidade de entrada
na cópia privada do kit. Ela chama a sonda antes da função principal
original, incluída sob o nome `xbox_game_main`. O cxbe do kit ativa `bLimit64MB`.
O construtor da imagem aceita apenas o XBE sem assinatura recém-gerado
com flags 5 e desativa esse bit em uma cópia da sonda (flags 1 no
deslocamento 0x124). Confere a identidade das seções, o endereço no
mapa e a imagem de disco. A e B continuam intactos.

Em `builds/helengine-xbox/xbox/harness/tuning/ram`, use `game.iso` e
`manifest.json`. Com o jogo carregado e pausado, leia 64 bytes em
`memory_type=cpu` no `virtualAddress` do manifesto. Use
`verify.verify(raw, mib)` com o tamanho solicitado e exija também o
registro do host. A estrutura tem 16 palavras de 32 bits little-endian
descritas em `fieldsLE32` e começa com `XBR128M!`.

A sonda consulta `MmQueryStatistics`, reserva um bloco baixo de 64 KiB
e, quando o kernel declara 128 MiB, outro de 64 KiB na metade superior.
Antes da primeira escrita, confere o limite, alinhamento e contiguidade
de todas as páginas de 4 KiB via `MmGetPhysicalAddress`. Grava padrões
distintos nas duas alocações mantidas ao mesmo tempo, lê todas as palavras
em ordem inversa, registra erros, libera a memória e publica o resultado.
Os endereços físicos registrados servem de evidência após a liberação.
A amostra prova acesso às páginas reservadas e não cobre todos os bytes da RAM.

| MiB solicitados | status | páginas do kernel | palavras lidas | digest |
| --- | --- | --- | --- | --- |
| 64 | 3 | 16384 | 16384 | 1927863749 |
| 128 | 2 | 32768 | 32768 | 1819811269 |

Status 0 e 1 indicam inicialização pendente. Status 4 indica falha.
O campo `stage` distingue consulta (1), alocação baixa (2), alta (3)
e leitura (4). Uma máquina de 128 MiB que entregue somente 64 MiB
ao programa reprova o ensaio de 128 MiB.

## Testes locais

No WSL com `HELWORKS_SWEET_TEMP` apontando à reserva em
`/mnt/c/sweet-temp/`, execute `python3 -B test_ram.py -v`.
Os testes compilam o seletor C e a sonda C++ com alocador simulado,
cobrem tamanhos, falhas, liberação e recibos adulterados. A prova em
jogo depende de execução separada no host integrado.

## Limite observado em 16/12/2026

O ensaio do Demo Disc em F600 usou a sonda com entrada explícita
(`game.iso` SHA-256 `2eedf78829aad91ae5cad7931d9f5be676bdcee9714ebc69596502cdbd1e06c6`).
O endereço virtual do relatório nesse disco é `0x32c000`.
Os registros de `tuning/trials/ram64A` e `tuning/trials/ram128A`
mostram respectivamente 67.108.864 e 134.217.728 bytes em `host.log`.
Em ambos, o relatório de `trial.json` devolveu 16.384 páginas, status 3,
bloco físico em `0x03fd0000`, digest 1927863749 e zero erros. A sonda
não solicitou memória alta porque o kernel declarou somente 64 MiB.

Neste ambiente, **o kernel declarou 64 MiB e o jogo verificou uma amostra
de 64 KiB nessa faixa. A prova de expansão para 128 MiB falhou**. O firmware do
ensaio foi `Complex_4627.bin` de SHA-256
`34f1c8ded59116436065783f8ad2ef0939df3cbfc76277ec9e5c41bf9ccb93cd`.
A medição por si só não isola a causa da limitação. Os inventários locais
e de servidor consultados continham essa mesma imagem. Para qualificar
outra combinação de firmware e máquina, execute de novo o controle e a
expansão e exija a evidência de páginas altas descrita acima.
