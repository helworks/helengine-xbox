# Xbox clássico · limites experimentais de I/O

O [patch](xemu-io.patch) destina-se ao xemu v0.8.136 em fc24584ce88f0915ad7f04775bb7712c2e3f49ee com emucap até 0026. A opção host preserva a velocidade disponível do backend. A opção model introduz limites artificiais no tempo do host. Os multiplicadores aumentam esses limites ou reduzem a espera do seek. Um disco lento continua lento. As referências iniciais são parâmetros de ensaio, sem calibração em hardware Xbox.

## Configuração antes do lançamento

Exportar no processo que inicia o MCP ou diretamente no ambiente de xemu. O lançador Linux examinado herda o ambiente e redireciona stderr para xemu.log no diretório privado da geração. Reiniciar para mudar os valores.

```bash
export HELWORKS_IO_MODE=model
export HELWORKS_DVD_READ=4 HELWORKS_DVD_SEEK=2
export HELWORKS_HDD_READ=1 HELWORKS_HDD_WRITE=1
export HELWORKS_IO_RUN_ID="$(python3 -c 'import secrets;print(secrets.token_hex(16))')"
```

Cada fator aceita um inteiro decimal canônico de 1 a 16, padrão 1. Modo ausente ou host desativa todas as esperas. Em model, fator 1 aplica a referência. Valores inválidos impedem a inicialização IDE, inclusive em host.

| Referência opcional | Padrão | Faixa |
| --- | ---: | ---: |
| HELWORKS_DVD_READ_BPS | 8388608 | 65536 a 1073741824 bytes/s |
| HELWORKS_DVD_SEEK_US | 20000 | 1 a 1000000 µs |
| HELWORKS_HDD_READ_BPS | 33554432 | 65536 a 1073741824 bytes/s |
| HELWORKS_HDD_WRITE_BPS | 25165824 | 65536 a 1073741824 bytes/s |

Depois de configurar os dois dispositivos, o xemu imprime uma linha iniciada por `HELWORKS_IO ` seguida de JSON. Conferir platform igual a xbox, mode igual a paced ou host, io com dvd_read, dvd_seek, hdd_read e hdd_write, clock igual a host-monotonic e os quatro valores de referência em minúsculas. Se fornecido, run_id precisa conter os mesmos 32 caracteres hexadecimais. Exigir uma única linha da geração atual no log cumulativo. Em host os fatores são informativos. A linha confirma configuração e não fornece uma medição de desempenho.

## Integração em cópia isolada

O [gerador](xemu_adapter_diff.py) lê a lista PATCHES e a trava de emucap, verifica o SHA-256 anterior e produz um diff que inclui o patch, a nova lista e o digest da concatenação na ordem de aplicação. Usar Linux com arquivos LF e cópia descartável autorizada de emucap. O build.sh limpa sua árvore de trabalho de xemu. Não apontar para um checkout compartilhado.

```bash
set -eo pipefail
python3 -B "$HARNESS/xemu_adapter_diff.py" "$EMUCAP_COPY" |
  git -C "$EMUCAP_COPY" -c core.autocrlf=false apply --whitespace=nowarn --check -
python3 -B "$HARNESS/xemu_adapter_diff.py" "$EMUCAP_COPY" |
  git -C "$EMUCAP_COPY" -c core.autocrlf=false apply --whitespace=nowarn -
```

O diff externo contém um patch com linhas de contexto em branco. Preservar seus espaços. Recompilar xemu pelo adaptador e o MCP da mesma cópia, pois src/launch/xemu/build.rs incorpora upstream.lock. Manter o novo emucap-xemu-build.json junto ao binário. Na pilha 0026 inspecionada o digest muda de b9e48969e1128cc3d1fa72bedf7a60d36d023b154f698539eb843d442bbab7a7 para 815c79353485daee94b7e21131589432b4965d1f86341ce833d4ccc1d817b4e1. Pilhas posteriores exigem nova validação.

## Modelo e verificação

Cada backend IDE reserva intervalos serializados por unidade nas leituras e escritas do bloco, incluindo DMA e PIO. A duração é o teto em ns de bytes divididos pela taxa efetiva. A corrotina aguarda apenas o saldo depois da operação real. A primeira leitura DVD não paga busca. Leituras descontínuas pagam uma busca. SEEK explícito válido reposiciona o cursor e espera sincronamente sob a trava global, podendo pausar a interface pelo intervalo escolhido. A leitura seguinte no mesmo endereço não paga novamente. O patch 0026 drena transferências sob icount dentro da instrução de acesso. Esses limites afetam tempo de parede. Não medem tempo de CPU convidada. A fila e o cursor não são serializados. Usar arranques novos, sem restauração de estados, troca de mídia ou qualificação de replay.

```bash
python3 -B test_xemu_io.py --scratch "$LEASE" --source "$XEMU_WITH_0026"
```

Fornecer pasta temporária própria com lease vigente e a árvore xemu antes deste patch. O teste extrai o C do patch e o compila com GCC em relógio controlado, usando substitutos para os serviços QEMU. O teste local passou nas oito configurações válidas e nas 14 negativas. A aplicação do diff externo foi verificada em cópia dos scripts e a do patch interno por git apply --check nos quatro fontes do host. O xemu completo ainda precisa de build e execução. Para medir, repetir o mesmo carregamento com mídia e HDD privado inicial idênticos em host, model com todos os fatores 1, depois um fator por vez. Registrar o recibo, os tempos reais e o conteúdo lido ou escrito.
