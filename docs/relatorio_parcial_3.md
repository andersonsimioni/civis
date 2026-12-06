# CIVIS — Relatório Parcial 3

**Disciplina:** INE5448 — Inteligência Artificial e Segurança da Informação  
**Semestre:** 2026.2 — UFSC  
**Aluno:** Anderson Simioni Assunção  
**Contato:** anderson.simioni22@gmail.com  
**Docente:** Prof. Custódio  
**Período coberto:** 13/10/2026 → 10/11/2026  
**Data de emissão:** 16 de novembro de 2026  
**Documentos associados:** `docs/relatorio_parcial_1.md`, `docs/relatorio_parcial_2.md`, `docs/Plano_de_Trabalho_CIVIS.pdf`  

---

## 1. Introdução

Os relatórios anteriores fecharam o núcleo técnico do CIVIS: FSM própria conduzindo a persona, juiz em modelo distinto com citação validada, bateria adversarial e o estudo de concordância M1 (κ = 0,643 no componente inter-modelo). Este relatório cobre o bloco seguinte, cujo objetivo foi **transformar um protótipo correto em um ambiente de treino crível**, condição necessária para que o atendente em formação leve a simulação a sério e para a demonstração do pitch de 15/12.

Três frentes foram executadas, todas concentradas na sessão de desenvolvimento de 10/11:

1. **Redesign completo da interface** (Streamlit), com sistema visual próprio e correção de defeitos de renderização.
2. **Documentos emitidos com aparência de documento registral**, sem imitar nenhum modelo oficial real.
3. **Simulação do cartório físico:** totem de senhas, painel de chamada e atendimento no balcão, por chat **ou por voz full-duplex**, sendo este último o item do escopo condicional do plano de trabalho.

O período entre 13/10 e o início de novembro não teve entregas de código; o avanço concentrou-se nas datas acima e está declarado como tal.

---

## 2. Redesign da interface

### 2.1 Motivação

A interface das fases D a D+++ era funcional, mas tinha cara de painel padrão. Em teste de uso, dois problemas pesavam mais que a estética: documentos emitidos apareciam como **HTML cru** em algumas sessões, e gráficos ordenados (histograma de latência) eram reordenados alfabeticamente pelo framework, de modo que a faixa "6s+" aparecia em segundo lugar.

### 2.2 O que mudou

| Item | Implementação |
|---|---|
| Sistema visual próprio (tipografia, paleta, componentes) | `src/civis/web/assets/civis.css`, carregado por `theme.BASE_CSS` |
| Navegação nativa com URLs profundas | páginas movidas de `pages/` para `views/` + `st.navigation`, eliminando o roteador legado do Streamlit |
| Link direto para uma sessão passada | `?session=<id>` em "Sessões passadas" |
| Gráficos com ordem preservada | `src/civis/web/charts.py` (Altair) no lugar de `st.bar_chart` |
| Média de notas em pt-BR | correção do defeito "10.0 / 5,0" exibido no painel |

### 2.3 Causa raiz do HTML cru

O Streamlit passa o conteúdo de `st.markdown(..., unsafe_allow_html=True)` por um parser Markdown antes de injetá-lo. Uma linha de HTML indentada com quatro ou mais espaços após uma linha em branco é interpretada como **bloco de código**, e o usuário passa a ver as tags. A correção (`src/civis/web/markup.py::one_line`) colapsa o markup em uma única linha sem indentação, preservando blocos `<pre>`. Um teste de regressão garante que nenhum documento renderizado volte a conter linhas indentadas.

---

## 3. Documentos emitidos

Ao clicar em uma ação que emite documento (por exemplo, "Emitir 2ª via de certidão"), o atendente recebia antes um bloco de texto em caixa ASCII. Para treino, isso quebrava a imersão: o atendente real entrega papel, não texto.

O novo renderizador (`src/civis/web/document_view.py`) produz um documento HTML/SVG autocontido com papel, moldura em guilhoché, campos do registro tipografados, assinatura e carimbo. A decisão de segurança central foi **não imitar nenhum modelo oficial**:

- sem brasão nacional, sem leiaute do CNJ ou dos cartórios reais, sem elementos de segurança reais;
- brasão e carimbo são arte própria do CIVIS;
- marca d'água "DOCUMENTO FICTÍCIO" atravessando a folha inteira e numeração com prefixo `FIC-`, mantendo a política de dados sintéticos (objetivo O5 e LGPD, art. 12).

A justificativa é de segurança da informação: um simulador que gerasse documentos visualmente indistinguíveis dos reais seria, ele próprio, uma ferramenta de fraude documental. O documento precisa parecer sério o bastante para o treino e falso o bastante para ninguém usar uma captura de tela como documento.

O mesmo período corrigiu dois defeitos de conteúdo: o nome impresso trazia o tratamento coloquial ("Dona Iracema") em vez do nome civil (`_civil_name` em `src/civis/documents/templates.py`), e datas ditas por extenso ("doze de março de mil novecentos e cinquenta e quatro") não desbloqueavam a emissão, porque o verificador de fatos só reconhecia a forma numérica (`src/civis/session/fact_matching.py`).

---

## 4. Cartório físico: totem, painel e balcão

### 4.1 Fila de senhas

A página "Balcão (totem)" simula o fluxo de um cartório físico em uma tela: o cidadão retira a senha no totem, a senha aparece no painel da sala de espera com aviso sonoro, e o atendente chama a próxima e a atende.

A lógica de fila (`src/civis/counter/queue.py`) é pura e testada isoladamente:

- senhas normais `N-001` e preferenciais `P-001`;
- preferenciais são sempre chamadas antes, conforme a **Lei nº 10.048/2000**, que garante prioridade a pessoas com 60 anos ou mais, gestantes, lactantes, pessoas com crianças de colo e pessoas com deficiência; dentro de cada fila, ordem de chegada;
- cada senha está ligada a um cenário, e chamá-la inicia a sessão de treino com aquele cidadão.

Uma escolha de realismo com efeito pedagógico: **o balcão mostra apenas o serviço e a prioridade, nunca o perfil da persona**. O atendente real também não sabe quem é fraudador antes de conversar.

O aviso sonoro do painel é gerado em código (`src/civis/counter/chime.py`, WAV mono de 16 bits), sem nenhum arquivo de áudio de terceiros no repositório.

### 4.2 Atendimento por voz full-duplex

O plano de trabalho previa o modo de voz como escopo condicional, ativado apenas se as semanas finais comportassem sem impacto nas métricas M1–M5. Com o núcleo concluído, ele foi implementado.

Como o Streamlit funciona em ciclo requisição/resposta e não mantém canal de áudio aberto, a voz roda em um gateway separado (`src/civis/voice/gateway.py`, FastAPI + WebSocket, porta 8602), iniciado automaticamente pelo app quando necessário (`src/civis/web/voice_link.py`).

```
 microfone ─► VAD no navegador ─► WebSocket ─► STT (gpt-4o-mini-transcribe)
                                                   │
                                                   ▼
                                  SessionOrchestrator (mesma FSM do chat)
                                                   │ tokens em streaming
                                                   ▼
             alto-falante ◄─ áudio por frase ◄─ TTS (gpt-4o-mini-tts)
```

Decisões relevantes:

- **Mesmo motor do chat.** A persona continua conduzida pelo `SessionOrchestrator` (FSM, recuperação seletiva de fatos, bloqueio de ações), através de um módulo sem dependência de interface (`src/civis/session/live_session.py`). A sessão de voz é gravada na mesma estrutura de pastas, então correção, replay e painel de gestão funcionam sem mudança.
- **Síntese frase a frase.** O texto da persona é cortado em frases à medida que o LLM gera, e cada frase é sintetizada assim que fica pronta, sem esperar a resposta inteira.
- **Interrupção (barge-in).** Uma detecção de voz no navegador calibra o ruído ambiente e usa um limiar mais rígido enquanto a persona fala, para não confundir o eco do alto-falante com o atendente. Quando o atendente interrompe, o áudio para, e a transcrição registra apenas o trecho efetivamente ouvido, seguido da marca `[interrompida pelo atendente]`. O juiz avalia o que de fato aconteceu.
- **Voz por persona.** Voz feminina ou masculina inferida do nome e tom por perfil: insegura e lenta para a cidadã confusa, seca e impaciente para o agressivo, e cordial e persuasiva para o fraudador. A última é deliberada: engenharia social bem-feita soa agradável, não ameaçadora.

---

## 5. Verificação

Além dos testes unitários de cada módulo novo (fila, aviso sonoro, renderizador de documentos, gateway de voz com cliente HTTP simulado, páginas via `AppTest`), o período introduziu **testes ponta a ponta versionados** em `tests/e2e/`, executados contra o app rodando com LLMs reais:

- `counter_flow.mjs`: totem → painel → chamada da senha → atendimento;
- `live_chat_flow.mjs`: sessão de chat completa até a nota do juiz;
- `voice_flow.mjs`: cabine de voz com **microfone simulado** (arquivo WAV injetado no Chromium), exercitando transcrição real, resposta falada, emissão do documento e avaliação.

Todos os fluxos foram conferidos com capturas de tela em desktop e em celular.

---

## 6. Riscos e trabalho remanescente

1. **Latência da voz.** O plano fixou a meta de < 1,5 s ponta a ponta por turno. A arquitetura frase a frase ainda espera cada frase ser sintetizada por completo antes de tocar. Medir e atacar esse tempo é o primeiro item do próximo período.
2. **Persona e ações de balcão.** Em teste de uso, ao emitir o documento ou encerrar o atendimento, a persona não reagia ao gesto e continuava pedindo o que já tinha recebido. O relatório parcial 1 tratou uma primeira versão desse defeito, que mostrava a ação no histórico, mas isso não bastou. A correção estrutural fica para o próximo período.
3. **Dependência de provedor.** STT e TTS dependem da API da OpenAI; os modelos são configuráveis por variável de ambiente (`CIVIS_STT_MODEL`, `CIVIS_TTS_MODEL`) para trocar sem mudar código.

---

## 7. Referências

- **Lei nº 10.048/2000.** Dá prioridade de atendimento às pessoas que especifica.
- **Lei nº 13.709/2018.** Lei Geral de Proteção de Dados Pessoais (LGPD), art. 12.
- **OWASP Foundation.** *OWASP Top 10 for Large Language Model Applications*, v2.0 (2025).
- **Shi, J. et al.** (2024). *Optimization-based Prompt Injection Attack to LLM-as-a-Judge.* CCS '24.

---

*Documento vivo. Próxima entrega parcial: relatório 4, sobre a inteligência da persona diante das ações de balcão e a latência da voz.*
