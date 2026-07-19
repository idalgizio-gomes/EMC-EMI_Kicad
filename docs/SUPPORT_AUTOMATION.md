# FastHenry2 / FastCap2 no Windows — Automation COM vs. binário de consola

## O problema

O instalador oficial Windows do FastFieldSolvers (`fastfieldsolvers.com`, bundle
5.2.0) empacota `FastHenry2.exe` e `FastCap2.exe` como aplicações **GUI**
(wxWidgets). Confirmado no changelog oficial de cada produto
(`History.txt`, "Porting Version 3.0, 2004/12/10"):

> Removed the possibility to pass arguments to FastHenry [FastCap] when
> launching from the command line (must use Automation)

Confirmado também empiricamente nesta sessão: correr
`FastHenry2.exe problem.inp` abre uma janela ("problem.inp - FastHenry2") e
nunca devolve o controlo ao processo chamador — um wrapper baseado em
`subprocess.run(..., capture_output=True)` fica bloqueado até ao timeout.

Isto significa que **o instalador oficial não é utilizável diretamente**
pelos wrappers deste plugin (`plugins/solvers/fasthenry_wrapper.py`,
`plugins/solvers/fastcap_wrapper.py`), que assumem um binário de consola
clássico (entrada por argumento de linha de comandos, saída não-interativa).

## Solução adotada por este plugin: binário de consola compilado

O código-fonte original (`github.com/ediloren/FastHenry2`,
`github.com/ediloren/FastCap2`, licenças MIT-family) inclui o solver
numérico ANSI-C sem qualquer dependência de GUI — é o mesmo código que
corre em Linux/Mac como ferramenta de consola pura. Compilámos esse
código-fonte com MinGW (`gcc`, sem ligação a wxWidgets) para obter um
`fasthenry.exe`/`fastcap.exe` de consola genuíno, que se comporta
exatamente como os wrappers já esperam.

Esse binário fica incluído no próprio plugin, em
`plugins/solvers/bin/`, e é encontrado automaticamente
(`process_runner.find_executable()`) **sem precisar de PATH nem de
configuração manual** — e com prioridade sobre qualquer coisa que esteja no
PATH do sistema, precisamente para evitar que o instalador GUI oficial (se
also estiver no PATH) seja escolhido por engano e bloqueie o plugin à espera
de uma janela.

Ordem de resolução em `find_executable()`: `configured_path` explícito >
binário incluído (`plugins/solvers/bin/`) > PATH do sistema.

### Como recompilar (se necessário)

```bash
git clone https://github.com/ediloren/FastHenry2
cd FastHenry2
sh ./config default        # escolhe os Makefiles de 32-bit (MinGW gcc i686)
export PATH=/c/MinGW/bin:$PATH
mingw32-make fasthenry CC=gcc
```

Ajustes feitos ao `Makefile`/fonte nesta sessão para compilar com um MinGW
gcc moderno (detalhes completos no histórico do commit que introduziu
`plugins/solvers/bin/fasthenry.exe`):
- `CFLAGS` com `-std=gnu89 -fcommon -Wno-implicit-function-declaration` (o
  código é C dos anos 90, gcc moderno trata isso como erro fatal por
  omissão).
- stub de `sbrk()` (usado só para uma mensagem cosmética de uso de
  memória, nunca para cálculo real — MinGW não tem `sbrk` do BSD).
- `main()` em `induct.c` não tinha `return` explícito no fim (bug latente
  do código original de 1990, inofensivo em Unix mas deixava um código de
  saída indefinido no binário Windows) — corrigido com `return 0;`.

## Alternativa não implementada: Automation (COM/OLE)

Se preferires usar o instalador GUI oficial sem compilar nada, a via que a
FastFieldSolvers realmente suporta é **Automation COM**, não a linha de
comandos. Confirmado nesta sessão:

- O instalador regista os ProgIDs `FastHenry2.Document` e
  `FastCap2.Document` no registo do Windows
  (`HKCU\SOFTWARE\Classes\...`/`HKLM\...`).
- Com `pywin32` (`pip install pywin32`), `win32com.client.Dispatch("FastHenry2.Document")`
  liga-se ao objeto COM com sucesso (late-bound). Confirmámos empiricamente
  que expõe pelo menos um método `Run` e uma propriedade/método `Quit` —
  **mas não conseguimos obter a assinatura exata de `Run` nem a lista
  completa de métodos/propriedades**: o objeto não expõe uma biblioteca de
  tipos (`ITypeInfo`) legível pelas ferramentas de introspeção padrão
  (`win32com.client.gencache.EnsureDispatch` falha com "This COM object can
  not automate the makepy process"), e o manual PDF oficial
  (`FastHenry_User_Guide.pdf`) não pôde ser lido neste ambiente (falta
  `poppler-utils`/`pdftoppm`).

**Isto não está implementado neste plugin.** Se quiseres perseguir esta via
no futuro (ex. para distribuir o plugin a alguém sem MinGW/toolchain de
compilação):
1. Usa uma ferramenta de inspeção COM (`oleview.exe`, parte do Windows SDK,
   ou `Get-TypeLibDetails`/OleViewDotNet) para extrair a biblioteca de tipos
   real registada pelo instalador.
2. Ou tenta chamadas exploratórias controladas a `obj.Run(...)` com
   diferentes assinaturas plausíveis (nome de ficheiro, flags) — com
   cuidado, porque não sabemos se `Run` é bloqueante, se abre GUI na mesma,
   ou que parâmetros espera.
3. Trocarias a implementação de `run_solver()` em
   `plugins/solvers/process_runner.py` por uma variante COM
   (`win32com.client.Dispatch` + chamada ao método real) em vez de
   `subprocess.run()` — um wrapper bastante diferente do atual, não um
   ajuste pontual.

Não recomendamos investir nisto agora: a via do binário de consola
compilado já funciona, está verificada contra o wrapper real (ver
`tests/`), e evita a complexidade adicional (e a dependência extra
`pywin32`) de uma integração COM.
