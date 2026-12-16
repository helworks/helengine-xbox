# Relógio de instruções e contador da NV2A

Use uma cópia independente de xemu v0.8.136
(`fc24584ce88f0915ad7f04775bb7712c2e3f49ee`) preparada pelo EmuCap até 0027.
Em Linux x86-64, execute `python3 -B apply.py PATH_XEMU` nesta pasta antes
do build. O aplicador valida as âncoras e rejeita uma segunda instalação.
O código requer inteiros de 128 bits do GCC ou Clang.

Cada processo recebe `HELWORKS_XBOX_CPU` e `HELWORKS_XBOX_GPU`, percentuais
decimais inteiros de 100 a 8000, sem sinais, espaços ou zeros iniciais.
Uma variável ausente vale 100. Sem ambas, o xemu preserva os cálculos nativos
e não publica telemetria. Use o perfil fixo de instruções do EmuCap com
`shift` de 0 a 3, `sleep=off` e `align=off`. Perfis inválidos encerram o
processo com erro. Use inicializações frias, sem migrar estados ou comparar
replays entre perfis.

## Interpretação

* **CPU.** Em `icount_get_locked`, a contribuição das instruções ao relógio
  virtual é `floor((instruções << shift) × 100 / CPU)` ns. O total inteiro
  evita perder frações a cada bloco. O deslocamento de tempo ocioso segue
  nativo. Em `icount_round`, o orçamento até um evento com prazo de N ns é
  `ceil(N × CPU / (100 << shift))` instruções. A contagem bruta de instruções
  permanece disponível e o campo `instruction_ns` do EmuCap descreve o valor
  base de `shift`. Use a telemetria adicional para saber o fator aplicado.
* **NV2A.** Quando o jogo lê PTIMER, o xemu calcula os ticks do núcleo com
  o PLL ativo. O ajuste retorna `floor(ticks × GPU / 100)` antes de aplicar
  o divisor programado pelo jogo. Isso muda o contador observado pelo
  convidado. O EmuCap esvazia PFIFO na instrução de envio, até faltar
  trabalho ou ocorrer um bloqueio. Não há um orçamento de rasterização
  nesse caminho. O fator GPU não aumenta a capacidade de desenho. Sem
  leituras de PTIMER pode não haver efeito observável.
* **Evidência.** O prefixo `HELWORKS_XBOX_CLOCKS ` em stderr precede JSON
  com `phase`, `cpu`, `gpu`, `shift`, `samples`, `base` e `adjusted`. A fase
  `config` confirma apenas configuração. A fase `cpu` conta atualizações
  positivas do contador de instruções e mostra tempos absolutos em ns
  sem o deslocamento ocioso. A fase `ptimer` conta leituras e mostra ticks
  absolutos do núcleo. Cada domínio emite em potências de dois. Considere
  o último registro de cada fase separadamente, sem somá-los. A fase
  `invalid` só inclui o nome da fase. O ritmo de apresentação do EmuCap
  continua independente.

## Testes sem emulação

Com TMPDIR apontando para uma reserva própria do Sweet Storage, execute

```bash
gcc -std=gnu11 -Wall -Wextra -Werror -O2 -fsanitize=undefined \
  -fno-sanitize-recover=all test_clocks.c -o "$TMPDIR/check"
python3 -B test_clocks.py "$TMPDIR/check"
```

O teste cobre 7.901 percentuais, quatro valores de shift, limites numéricos,
ausência de configuração e rejeição de entradas inválidas.
