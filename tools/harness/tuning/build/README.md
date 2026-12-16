# Build privado do xemu

Defina `HELWORKS_SSH_TARGET` com o alias SSH do servidor que possui a ?rvore de build 0027. Em modo `--offline`, essa vari?vel ? dispensada.

Na raiz de helengine-xbox, use Python 3.11+, Docker Linux e uma reserva Sweet Storage nova.

```powershell
python -B tools/harness/tuning/build/setup.py $Lease
python -B tools/harness/tuning/build/verify.py
```

O setup copia por SSH em leitura os fontes e os caches Ninja e Cargo da revisão 0027 e o compilador Rust. Se necessário, carrega a imagem por digest no Docker local, onde ela fica em cache. Use `--offline` com a mesma reserva para repetir o build. A compilação usa contêiner sem rede como UID 1000, com limite de 10 GiB, seis CPUs, entradas somente leitura e tmpfs privados. A entrega fica em `builds/helengine-xbox/xbox/harness/tuning/host`.

A receita valida as fontes alteradas e os 27 patches originais, aplica I/O como 0028, gera 0029 para memória, relógios e NV2A e compara a reaplicação byte a byte. Os demais objetos e dependências do servidor são considerados confiáveis. O hash concatenado dos 29 patches é incorporado no MCP recompilado. A bridge da revisão 0027 recebe a identificação em tempo de execução. A verificação confere o manifesto e o lock sem iniciar o emulador. A receita não garante igualdade binária entre máquinas.
