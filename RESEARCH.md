# Pesquisa: plugin KiCad de análise EMC/EMI/SI — base para arquitetura

> Compilado a partir de 108 pesquisas paralelas (fan-out + fetch + verificação adversarial 3-voto) mais uma leitura direta das 155 claims extraídas das fontes, feita à mão depois de duas execuções do workflow de deep-research terem esgotado o limite de sessão a meio da fase de síntese automática. Cada claim abaixo tem a fonte entre parênteses; as marcadas ✅ passaram verificação adversarial (2-3 votos a favor), as restantes vêm diretamente da extração de fonte sem terem sido ainda contra-verificadas.

## 1. Resumo executivo — arquitetura recomendada

**Não escrever nenhum solver de campo eletromagnético de raiz.** A pesquisa confirma que existe um ecossistema maduro de solvers open-source, com licenças compatíveis com GPL-3.0, cobrindo cada sub-problema pedido:

| Análise pedida | Ferramenta recomendada | Como integrar |
|---|---|---|
| Parasitas R/L (indutância de traço/via, resistência) | **FastHenry2** (MIT/porta Windows nativa) | gerar ficheiro de geometria a partir da PCB → correr FastHenry2 → matriz Z=R+jωL → `MakeLCircuit` gera modelo SPICE |
| Capacitância parasita / acoplamento capacitivo | **FastCap2 / FasterCap** (MIT, família FastFieldSolvers) | mesma família do FastHenry2, mesmo padrão de integração via geometria → binário → resultado |
| Crosstalk, reflexões, ringing, impedância de linha | **scikit-rf** (BSD) | biblioteca Python pura, lê ficheiros Touchstone (.sNp) produzidos pelos solvers acima; faz cascata, de-embedding, conversões s/z/y/abcd — é a camada de pós-processamento, não um solver em si |
| Simulação de ringing/reflexões no domínio do tempo | **ngspice** | os modelos SPICE gerados pelo FastHenry2/scikit-rf alimentam o ngspice para ver a forma de onda real |
| Campo completo (EMI radiada, se necessário no futuro) | **openEMS** (GPLv3, FDTD 3D) | mais pesado a compilar (Linux-first, muitas dependências) — tratar como opção avançada/opcional, não base do MVP |
| Referência de arquitetura de plugin KiCad para este domínio | **Steffen-W/KiCad-Parasitics** (GPL-3.0, mesmo autor do fork já feito) | plugin já existente, já resolve resistência/indutância entre pads, usa `ngspice` + `bfieldtools`; estudar a estrutura antes de desenhar o novo plugin |
| Heurísticas de EMC (via stitching, desacoplamento, planos de massa) | **EMC Auditor** (repo comunitário, MIT) e o padrão do preprint EMF Inspector | regras configuráveis em TOML, arquitetura modular de "checkers" — padrão diretamente reutilizável |

## 2. Ferramentas — detalhe por ferramenta

### FastHenry2 (indutância/resistência)
- Porta Windows nativa do FastHenry original (MIT, Mattan Kamon/MIT). ✅
- Calcula indutância/resistência própria e mútua, dependentes de frequência, para geometrias 3D arbitrárias — considerado "golden reference" na indústria. ✅
- Input: ficheiro de geometria com segmentos retilíneos (condutividade, dimensões, frequência); output: matriz de impedância Z=R+jωL, com utilitário `MakeLCircuit` para gerar modelos SPICE (lumped ou dependentes de frequência). ✅
- Permite discretizar a secção transversal do condutor em filamentos paralelos → captura efeito pelicular/proximidade a alta frequência. ✅
- Binários e código-fonte MIT disponíveis para download — não obriga a compilar em Windows. ✅

### FastCap2 / FasterCap (capacitância)
- Solver BEM de capacitância quase-estática 3D, "golden reference" para extração de capacitância parasita. ✅
- Porta Windows com GUI construída com Visual Studio 2013 Community (grátis para open-source); branch Linux via MinGW. ✅
- Mantido pela mesma empresa (FastFieldSolvers) que FastHenry2 e FastImp (simulador full-wave de impedância/S-parâmetros) — família coerente de ferramentas.
- Licença: MIT (master original) + variante Whiteley Research; página do repo não declara licença de forma explícita em alguns forks — **verificar licença exata antes de embutir binários**, tratado como risco a confirmar. ⚠️

### scikit-rf (pós-processamento RF/SI)
- Biblioteca Python pura, BSD, `pip install scikit-rf` — corre dentro do próprio plugin, sem processo externo. ✅
- Lê/escreve Touchstone (.s2p/.sNp) — é exatamente o formato que o FastHenry2/FastCap2/FastImp produzem como output, fechando o ciclo solver → ficheiro → scikit-rf → análise. ✅
- Cascata de redes, de-embedding, conversões s/z/y/abcd/t, calibração (SOL/TRL/SOLT) — cobre crosstalk (via S-parâmetros), descasamento de impedância, reflexões. ✅
- **Esta é provavelmente a peça central do plugin**: é a única ferramenta 100% Python, sem compilação nenhuma, license-compatível de forma inequívoca.

### openEMS (campo completo, FDTD 3D)
- GPLv3, solver FDTD 3D completo, scriptável via Python (bindings Cython) ou Octave/Matlab. ✅
- Suporta materiais dispersivos (Drude/Lorentz/Debye), útil para EMI radiada a sério — mas é a ferramenta mais pesada da lista.
- Depende de CSXCAD, fparser, TinyXML, HDF5, VTK, Boost ≥1.46 — build não trivial; suporte Windows existe via `vcpkg`, mas o desenvolvimento primário é Linux. ⚠️ **Risco de compilação em Windows confirmado pela pesquisa** — tratar como funcionalidade avançada opcional, não pré-requisito do MVP.

### KiCad-Parasitics (Steffen-W — mesmo autor do fork já feito)
- GPL-3.0, plugin KiCad já publicado, calcula resistência DC, área de cobre e indutância de loop entre dois pads/vias selecionados. ✅
- Usa `ngspice` para a rede de resistência, e `bfieldtools` (BEM em malhas triangulares) como dependência opcional para indutância. ✅
- Suporta os dois modos de invocação: plugin clássico pcbnew (KiCad 7-9) e script externo via IPC API (KiCad 9+). ✅
- Dependências: `bfieldtools`, `shapely`, `triangle`, `trimesh`, `scipy<1.14` + binário `ngspice` externo — cadeia de dependências não trivial, sobretudo em Windows. ⚠️
- **Ação recomendada**: ler o código deste plugin antes de desenhar o novo — mesmo autor, mesma licença, resolve um subconjunto do problema (parasitas) que o novo plugin também precisa.

### EMC Auditor (heurísticas de EMC, não solver)
- Plugin KiCad, MIT, corre diretamente sobre `.kicad_pcb`, marca violações visualmente na placa. ✅
- Regras cobertas: filtragem EMI em ligações de conectores, via stitching (vias de retorno GND perto de vias de sinal), proximidade de condensadores de desacoplamento aos pinos de alimentação do IC, continuidade do plano de massa sob traços de alta velocidade, comprimento de rede/distância à margem/impedância controlada. ✅
- Regras configuráveis via TOML (`emc_rules.toml`), arquitetura modular (checkers coordenados por um orquestrador central) + ficheiros `.kicad_dru` prontos para JLCPCB/PCBWay. ✅
- Implementa também verificação de clearance/creepage IEC60664-1 via grafo de visibilidade + Dijkstra/A*. ✅
- **Padrão de arquitetura diretamente reutilizável** para a camada de regras/heurísticas do novo plugin, independente dos solvers numéricos.

### EMF Inspector (preprint académico, engrXiv, não peer-reviewed)
- Ferramenta Python que faz parsing direto de `.kicad_pcb` (parser S-expression próprio, sem passar pela API do KiCad) e estima EMI via 3 modelos físicos rápidos: Biot-Savart, quase-estático de campo próximo, e ressonância corrigida por substrato — **sem** solver de campo completo. ✅
- Inclui um motor de regras heurístico (12 regras) que explica defeitos prováveis de EMI/layout, produzindo mapas de calor de EMI a nível de placa.
- Licença: CC-BY-4.0 — **é uma licença de conteúdo/documentação, não uma licença de software**; não há garantia de reutilização direta de código sob essa licença para um plugin GPL-3.0. ⚠️ Trabalho de autor único, não revisto por pares — tratar as claims de precisão com cautela, é prova de conceito, não ferramenta validada.

### MMTL (Multi-conductor Multi-transmission Line)
- Simulador EM 2D que calcula parâmetros por unidade de comprimento (R, L, C, G) a partir da geometria da secção transversal da linha de transmissão — aplicável diretamente a crosstalk/SI de traços. ✅
- Origem: investigação Mayo Foundation (meados dos anos 80), lançado publicamente em 2004; o fork no GitHub (2015) é uma continuação após o SourceForge original ter parado — **código maduro mas possivelmente pouco mantido**. ✅
- Licença GPL-2.0 (compatibilidade com GPL-3.0 precisa de verificação — GPLv2-only não é automaticamente combinável com GPLv3-only sem reclicenciamento). ⚠️
- GUI (TNT) depende de stack Tcl/Tk pesado — usar só a parte do solver via linha de comandos, não a GUI.

### MagnetiCalc / biot-savart (campo magnetostático, uso indireto)
- **MagnetiCalc**: biblioteca+GUI Python, licença ISC (permissiva, compatível), testado em Windows 10/11, instalável via `pipx`. Calcula campo B/A, energia, auto-indutância via Biot-Savart para geometrias de fio arbitrárias — **não é um solver de EMC/PCB**, só magnetostático puro. Útil apenas indiretamente (indutância/acoplamento em condutores tipo fio, não traços de PCB). ✅
- **biot-savart** (vuthalab): licença CC BY-NC-SA 4.0 — **não comercial, incompatível com uso geral num plugin GPL-3.0 redistribuído livremente**. ⚠️ Performance escala ao cubo com a resolução da grelha volumétrica — impraticável à escala de PCB (mm/µm) sem grelhas finas caras computacionalmente. **Não recomendado para este projeto.**

### Papers académicos (não são ferramentas prontas a usar)
- **KAN/PINN para EMI** (Qian & Kheir, arXiv maio 2024, apresentado no ISBCom 2024): explora Kolmogorov-Arnold Networks como substituto de simulação EM full-wave para reduzir custo computacional — proposta de investigação early-stage, não ferramenta madura. Não aplicável a curto prazo.
- **GPT+RAG para controlar EDA via linguagem natural**: propõe usar RAG para ancorar um LLM na documentação da ferramenta EDA (inclui KiCad, Cadence, Altium) em vez de comandos/scripting diretos — relevante como ideia para o plugin de Chat Assistant já em construção, não para o plugin EMC/EMI.

## 3. Integração com o KiCad — IPC API vs pcbnew clássico

- KiCad 9.0+ introduziu a **IPC API**: interface estável e versionada, não quebra quando o C++ interno do KiCad é refatorado (ao contrário da API SWIG/pcbnew clássica). ✅
- Comunicação via **Protobuf sobre socket local** (named pipe no Windows, Unix domain socket em Linux/macOS), endereço em `KICAD_API_SOCKET` — o plugin corre como processo externo, não in-process. ✅
- Bindings Python oficiais: pacote `kicad-python` (PyPI), importado como `kipy`. ✅
- Todos os valores espaciais vêm em **nanómetros** — é preciso dividir por 1e6 para obter milímetros em qualquer cálculo de geometria EMC/SI. ✅ (detalhe fácil de esquecer e produzir resultados 1 000 000× errados)
- **Limitação confirmada**: em KiCad 9 e 10 a IPC API só cobre o editor de PCB, sem suporte a exportação/plotting, e exige uma instância GUI do KiCad a correr (sem modo headless/batch) — estas limitações só desaparecem no KiCad 11. ✅ Funcionalmente, o âmbito da IPC API no KiCad 9 é aproximadamente equivalente ao sistema de Action Plugins clássico (disponível desde o KiCad 5), não uma superação estrita.
- **Implicação prática**: para extração detalhada de stackup/net/camadas pode ainda ser necessário recorrer à API SWIG/pcbnew clássica ou parsing direto do `.kicad_pcb` (como o EMF Inspector faz), em paralelo com a IPC API — nenhuma das duas cobre tudo sozinha.

## 4. Licenciamento — o que é seguro combinar com o fork GPL-3.0

- **MIT, BSD (2 e 3 cláusulas, não a 4ª cláusula original), LGPL, Apache 2.0** → todas compatíveis com GPL-3.0 (código sob estas licenças pode ser incorporado num projeto GPL). ✅
- **GPL-3.0 + GPL-3.0** → compatível trivialmente (mesmo caso do KiCad-Parasitics e openEMS). ✅
- **GPLv2-only** → **incompatível** com GPLv3-only sem reclicenciamento explícito dos detentores de copyright — relevante para o MMTL (GPL-2.0) e qualquer ferramenta EDA antiga licenciada estritamente como GPLv2. ⚠️
- **CC-BY-4.0 / CC-BY-NC-SA-4.0** → são licenças de conteúdo/documentação, não licenças de software; **não dão uma base legal clara para reutilizar código** (o CC-BY-NC-SA da biot-savart é adicionalmente não-comercial, o que a exclui de qualquer redistribuição livre). ⚠️
- Ligação estática vs dinâmica a uma biblioteca como "obra derivada" sob copyleft é uma questão legalmente disputada (mencionado por precaução, não é bloqueador prático aqui já que a estratégia de integração recomendada é sempre por **processo externo + ficheiro intermédio** — subprocess para os solvers C/C++, nunca linking direto — o que evita esta ambiguidade por completo).

## 5. Riscos técnicos a antecipar

1. **Compilação em Windows**: openEMS é o único solver com risco real confirmado (Linux-first, muitas dependências pesadas: HDF5, VTK, Boost). FastHenry2/FastCap2 têm portas Windows nativas ou binários pré-compilados — risco baixo.
2. **Dependências pesadas do KiCad-Parasitics** (`bfieldtools`, `shapely`, `triangle`, `trimesh`, `scipy<1.14`, `ngspice` externo) — se for reutilizado como base, replicar esta cadeia de instalação.
3. **Licença por confirmar** em alguns forks do FastCap2 (não declarada explicitamente no README) — verificar junto da FastFieldSolvers antes de distribuir binários.
4. **IPC API incompleta no KiCad 9/10** — план de arquitetura tem de assumir que alguma extração de dados (stackup, camadas dielétricas detalhadas) pode exigir parsing direto do `.kicad_pcb`, não só a IPC API.
5. **Unidades em nanómetros na IPC API** — erro fácil e silencioso se esquecido na conversão.

## 6. Próximos passos sugeridos

1. ✅ **Implementado** — primeira fatia vertical do plugin (`com.github.idalgizio-gomes.kicad-emc-emi`, MIT, ver `plugins/`): geometria de condutores introduzida manualmente (largura, comprimento, altura sobre GND), `plugins/solvers/process_runner.py` (subprocess genérico com exceções tipadas `SolverNotFoundError`/`SolverExecutionError`/`SolverTimeoutError`, nunca finge sucesso se o binário não existir), `plugins/solvers/fasthenry_wrapper.py` (gera `.inp`, corre o FastHenry2, faz parsing do `Zc.mat` em indutância própria/mútua e coeficiente de acoplamento — a feature de crosstalk indutivo), `plugins/solvers/fastcap_wrapper.py` (gera geometria `.qui`/`.lst`, corre FastCap2/FasterCap, faz parsing da matriz de capacitância — crosstalk capacitivo), e `plugins/emc_gui.py` (diálogo wx com grelha editável de condutores, botão "Calcular" em thread de fundo via `wx.CallAfter`, tabela de resultados). i18n (pt como língua-fonte) e tema claro/escuro/sistema seguem a convenção do LibForge. Testes em `tests/` cobrem geração de `.inp`/`.qui`, parsing de saída e os caminhos de erro do `process_runner` com fixtures sintéticas — nenhum requer os binários reais instalados.
2. Ler o código-fonte do `Steffen-W/KiCad-Parasitics` (mesmo autor do LibForge) como referência de arquitetura de plugin + padrão de invocação de `ngspice`.
3. Integrar `scikit-rf` como camada de pós-processamento (S-parâmetros, Touchstone) sobre os resultados já produzidos pelo FastHenry2/FastCap2.
4. Decidir se a extração de geometria da placa usa a IPC API (`kicad-python`/`kipy`) ou parsing direto do `.kicad_pcb` (mais robusto a limitações da API, mas menos "oficial") — provavelmente os dois, como o KiCad-Parasitics já faz — para substituir a introdução manual de geometria da v1 por seleção real de trilhos/nets na placa aberta.
5. Desenhar a camada de regras/heurísticas (via stitching, desacoplamento, planos de massa) inspirada na arquitetura modular do EMC Auditor (checkers + TOML de configuração), separada da camada de solvers numéricos.
6. Confirmar a licença exata dos binários FastCap2 antes de os empacotar com o plugin (o wrapper atual já procura tanto `fastcap`/`fastcap2` como `FasterCap` no PATH, sem embutir nenhum binário).
7. Simulação de ringing/reflexões no domínio do tempo via `ngspice`, alimentado pelos modelos SPICE que o `MakeLCircuit` do FastHenry2 pode gerar a partir do `Zc.mat`.
