# Xbox original · SaveLoad com movimento de câmera

O cubo do Demo Disc fica parado sem comandos. A primeira admissão de 16/12/2026
reprovou a comparação visual entre 3004 e 3124. O roteiro aqui mantém os mesmos
quadros e repete dois movimentos em cada passagem, inclusive depois das duas cargas.

| Trecho | Botão | Quadros pressionado | Quadros solto |
| --- | --- | ---: | ---: |
| 2944 a 3004 | Cima | 30 | 30 |
| 3004 a 3124 | Direita | 42 | 78 |

O produtor exige três imagens distintas entre a origem e os dois destinos. Os
revisores conferem os botões e durações, além das comparações de estado e vídeo
do kit original. A timeline identifica cada movimento como entrada do controle.

## Preparar o kit privado

Use Python 3.11 ou posterior. A entrada é o arquivo original em
`docs/codex/platform-resume/xbox-saveload/capture-20261215/capture.tar` no
workspace. A saída deve ser um diretório novo em armazenamento privado.

```bash
set -euo pipefail
umask 077
python3 -I -B prepare.py "$ARCHIVE" "$K"
python3 -I -B check_inputs.py "$K"
python3 -I -B "$K/kit.py" verify
```

- O SHA-256 de `capture.sha256` deve ser `3f924b6405bfa342d740dd5e0bb4c4559e996d612a8c7cfe9e9f32927acc22b2`.
- O SHA-256 de `pair-20261215/record.sha256` deve ser `49039662a146660a7db2cb673e7d0011d801fd1bc25df58b840d8d049d7446e4`.

## Captura e revisão

Siga as etapas de admissão, revisão, captura definitiva e nova revisão do
`README.md` de `capture-20261215`, com o diretório `K` gerado acima e
`producer` igual ao novo hash de `record.sha256`. As duas políticas, o candidato
0027, o verificador do site e a guarda de espaço são os originais. Cada captura
exige uma tela Xvfb privada no contêiner sem rede, com áudio desativado.

A admissão deve satisfazer os 38 critérios e receber exatamente o veto de
`singleRun=false`. Confira os clipes antes da definitiva. A definitiva exige
`fullApproval=true`, `singleRun=true`, `policyValidated=true` e zero erros.
Use os hashes `audit` emitidos pelas revisões de cada captura para criar a
projeção local de cinco arquivos.

```bash
node "$K/post-20261215/project.mjs" "$ADM" "$FULL" "$ADM_AUDIT" "$FULL_AUDIT" "$K/tools/proof-run.mjs"
```

Essa primeira projeção em `$FULL/public` ainda contém referências do gravador.
Para gerar os cinco arquivos do site, execute a segunda etapa para um diretório
novo, com o caminho absoluto do validador real em `SITE_VALIDATOR`.

```bash
node project_public.mjs "$FULL/public" "$FULL/bundle/receipt.json" "$OUTPUT" "$SITE_VALIDATOR"
```

O projetor confere o recibo técnico, mantém os bytes do recibo resumido e
dos vídeos e preserva os vínculos da gravação em `manifest.json`. A timeline
de apresentação contém apenas os eventos do trecho. Os identificadores dos
eventos, verificações, quadros após a entrada e recusas ficam em
`sourceEvents`, `inWindowChecks` e `commandDetails`. Valide em uma cópia
isolada do site com `node tools/make-proof-timelines.mjs --check`.
Os relatórios integrais, o master e os estados permanecem no armazenamento privado.
