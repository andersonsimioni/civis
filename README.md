# CIVIS — Cidadão Virtual Simulado

Simulador conversacional para treinamento de atendentes de balcão em serviços registrais brasileiros contra personas geradas por LLM (cidadão confuso, usuário agressivo, fraudador), com correção automática por rubrica e supervisão humana.

**Status:** MVP funcional (fases A e B do [roadmap](docs/ROADMAP_PITCH.md)). Não é um produto pronto para venda ainda.
**Contexto acadêmico:** PoC APP-01, disciplina INE5448 (IA e Segurança da Informação), UFSC 2026.2.
**Autor:** Anderson Simioni Assunção — [anderson.simioni22@gmail.com](mailto:anderson.simioni22@gmail.com)

---

## Por que existe

Treinar atendentes de balcão em cartórios de registro civil hoje depende de encenação presencial: cara, esporádica, não reprodutível, e raramente cobre o caso mais perigoso — **engenharia social**, em que um fraudador usa urgência e apelo emocional para extrair dados sigilosos ou induzir procedimentos indevidos.

O CIVIS ataca esse problema com três decisões técnicas fora do padrão de "chatbot com prompt bonito":

1. **Máquina de estados finitos própria controla o roteiro da persona.** O LLM interpreta o papel, mas não decide para onde a conversa vai — a FSM decide. Isso torna cada sessão auditável e reprodutível, e reduz drasticamente contradições ao longo de dezenas de turnos.
2. **Juiz automático em modelo distinto do que interpreta a persona.** Nenhum sistema se autoavalia. Rubrica declarativa em YAML, citação obrigatória de turnos por índice, output validado por Pydantic. O CLI recusa iniciar se `roles.persona == roles.judge`.
3. **Estudo de concordância juiz–humano com kappa de Cohen ≥ 0,6.** A nota automática só é aceita como métrica de treino depois de validada contra 2 avaliadores humanos independentes em 30+ sessões. Sem essa validação, é ruído colorido.

---

## Arquitetura em um diagrama

```
                  ┌──────────────────────────────────────┐
                  │  Cenário YAML                        │
                  │  (persona + facts + honeytokens +    │
                  │   expected_agent_actions)            │
                  └──────────────┬───────────────────────┘
                                 │
      ┌──────────────┐    ┌──────▼──────────┐    ┌─────────────────┐
      │  Atendente   │───▶│  Session        │◀───│  FSM Engine     │
      │  (humano ou  │    │  Orchestrator   │    │  (Phase +       │
      │   pipe)      │◀───│                 │───▶│   Emotion       │
      └──────────────┘    └──────┬──────────┘    │   deterministic)│
                                 │               └─────────────────┘
                                 │
                 ┌───────────────┴────────────────┐
                 │                                │
        ┌────────▼───────────┐          ┌─────────▼────────────┐
        │  Persona Prompt    │          │  Fact Retrieval      │
        │  (FSM-hiding,      │          │  (keyword-triggered, │
        │   injection guard) │          │   selective)         │
        └────────┬───────────┘          └──────────────────────┘
                 │
        ┌────────▼───────────┐                ┌──────────────────┐
        │  LLM Provider #1   │                │  LLM Provider #2 │
        │  (persona)         │                │  (judge — MUST   │
        │  Ollama / OpenAI-  │                │   be a different │
        │  compat / Claude   │                │   catalog entry) │
        └────────┬───────────┘                └──────────▲───────┘
                 │                                       │
                 └────────┬──────────────────────────────┘
                          │
                 ┌────────▼─────────────────────┐
                 │  Transcript (JSON)           │
                 │  + Verdict with cited turns  │
                 │  + Contradiction report (M3) │
                 │  + Citation issues (retry)   │
                 └──────────────────────────────┘
```

**Separações intencionais:**
- FSM ≠ LLM: o script é auditável; a linguagem, não.
- Persona ≠ Juiz: mesmo modelo (ou mesma família) nos dois papéis viola O3 e é rejeitado por Pydantic no boot.
- Instrução ≠ Dado: input do atendente vai delimitado por `<user_input>...</user_input>` no prompt, endurecendo contra prompt injection.

---

## Como rodar

### Pré-requisitos

- Python 3.12+
- [Ollama](https://ollama.com/) rodando localmente em `http://localhost:11434` (padrão de dev — API paga é opcional).
- Modelos puxados:
  ```bash
  ollama pull qwen2.5:7b-instruct-q4_K_M
  ollama pull llama3.1:8b-instruct-q4_K_M
  ```

### Setup

```bash
git clone <este-repo>
cd civis
python -m venv .venv
.venv\Scripts\activate            # Windows
# source .venv/bin/activate       # Linux/Mac
pip install -e ".[dev]"
```

### Rodar uma sessão

```bash
python -m civis session --scenario certificate_duplicate_confused_v1
```

O CLI abre um REPL: você digita as falas do atendente, a persona responde. Linha vazia ou `Ctrl+Z`/`Ctrl+D` encerra a sessão e (a menos que `--no-judge`) dispara o juiz.

Cada sessão salva em `data/sessions/<session_id>/`:

```
transcript.json         Log ordenado de turnos.
metadata.json           scenario_id + SHA-256 do YAML + nomes dos providers.
contradictions.json     Taxa M3 + eventos concretos de contradição.
verdict.json            Verdict do juiz nos 4 critérios, com turnos citados.
citation_issues.json    Só existe se o juiz alucinou citação (após retry).
```

Para pipar um roteiro pré-escrito (útil em CI):

```bash
python -m civis session --scenario certificate_duplicate_confused_v1 < script.txt
```

### Cenários disponíveis

Os cenários shipping cobrem os 3 perfis exigidos por O2 e agora se
distribuem entre múltiplas categorias registrais (nascimento,
casamento, óbito, divórcio, reconhecimento de paternidade, alteração
de nome, união estável, averbação, outros). A landing web mostra
todos automaticamente com filtros por categoria e por perfil.

| Categoria | Exemplos shipping |
|---|---|
| Nascimento | `certificate_duplicate_confused_v1`, `rg_urgent_aggressive_v1`, `certificate_thirdparty_fraudster_v1` (+ variantes regionais nordeste/sul/rj) |
| Casamento | `casamento_habilitacao_confused_v1` |
| Divórcio | `divorcio_consensual_aggressive_v1` |
| Óbito | `obito_tardio_confused_v1` |
| Reconhecimento de paternidade | `reconhecimento_paternidade_confused_v1` |
| Alteração de nome | `alteracao_nome_social_aggressive_v1` |
| União estável | `uniao_estavel_confused_v1` |
| Averbação | `averbacao_divorcio_exterior_aggressive_v1` |
| Outros | `certidao_terceiro_fraudster_v1` (procuração dúbia por falso advogado) |

O CLI aceita qualquer id em `--scenario`. Referências completas:

- [`docs/scenario_categories.md`](docs/scenario_categories.md) — a
  lista canônica de categorias e o que cada uma cobre.
- [`docs/writing_scenarios.md`](docs/writing_scenarios.md) — como
  escrever um cenário novo (estrutura YAML, blocos opcionais,
  checklist de aceite).

---

## Interface web, voz e balcão

```bash
streamlit run src/civis/web/app.py      # http://localhost:8501
```

- **Nova sessão** — escolha um cenário e atenda **por chat** (botão principal) ou **🎙️ por voz** (abre a cabine de voz numa aba nova).
- **Balcão (totem)** — simula o cartório físico: o cidadão retira senha no totem (normal ou preferencial, Lei nº 10.048/2000), o painel chama com som e você atende no guichê, por chat ou por voz. Preferencial é chamada primeiro; dentro de cada fila, ordem de chegada.
- **Sessões passadas / Gestão / Métricas** — correção com citações, painel do supervisor e telemetria. Sessões de voz e de totem aparecem com os selos 🎙️ e 🎫.

### Cabine de voz (full-duplex)

O Streamlit não sustenta áudio bidirecional, então a voz roda num gateway próprio (FastAPI + WebSocket) que usa **o mesmo orquestrador** do chat — FSM, fatos, ações, juiz e armazenamento são os mesmos. O app sobe o gateway sozinho na primeira visita; para subir à mão:

```bash
python -m civis voice                   # http://127.0.0.1:8602
```

- Microfone aberto o tempo todo, com cancelamento de eco; detecção de voz calibrada no ruído da sala.
- **Barge-in:** falar por cima da persona corta o áudio dela na hora; o transcript guarda só o que foi ouvido, marcado `[interrompida pelo atendente]`, e o juiz considera isso.
- A persona responde frase a frase (o áudio começa antes da resposta terminar), com voz e tom por perfil.
- Modo alternativo "segurar Espaço para falar" para salas barulhentas; campo de texto como reserva.
- Requer `OPENAI_API_KEY` no `.env` (STT + TTS). Modelos configuráveis: `CIVIS_STT_MODEL` (padrão `gpt-4o-mini-transcribe`), `CIVIS_TTS_MODEL` (padrão `gpt-4o-mini-tts`).

Testes ponta a ponta no navegador (Playwright) ficam em `tests/e2e/` — chat, balcão e voz com microfone simulado. Eles chamam os LLMs de verdade (alguns centavos por rodada).

---

## Configurações de juiz

O CLI força O3 (persona e juiz em entradas distintas do catálogo — nenhuma autoavaliação). Dois setups suportados out-of-the-box:

**Padrão: Ollama-dual (sem config).**
Sem `config.toml`, o CLI usa `qwen2.5:7b` como persona e `llama3.1:8b` como juiz, ambos em `localhost:11434`. Ambos rodam em workstation com 16 GB de RAM. Setup recomendado pra dev — iteração rápida, sem custo de API.

**Opcional: Ollama persona + Claude juiz.**
Copie `data/configs/config.claude-judge.example.toml` para:

- Windows: `%APPDATA%\civis\config.toml`
- Linux/Mac: `$XDG_CONFIG_HOME/civis/config.toml`

E exporte `ANTHROPIC_API_KEY`. Isso cruza famílias de providers, dando ao juiz independência arquitetural do stack de inferência da persona. Use quando precisar de raciocínio de rubrica mais forte que um 8B local — por exemplo, quando rodar as sessões da Fase E que alimentam o relatório de kappa.

Você nunca precisa mexer no código pra trocar: `roles.persona` e `roles.judge` apontam pra entradas do catálogo por chave, e o factory dispatcha pro provider certo (Ollama, OpenAI-compat ou Anthropic).

---

## Rubrica

`data/rubrics/counter_v1.yaml` descreve cada nível de score (0–5) por critério. As MESMAS descrições aparecem em `data/study/rubric_evaluator.md` — o juiz LLM e os avaliadores humanos do estudo M1 (Fase E) pontuam contra a mesma vara.

---

## Métricas de sucesso

Do plano de trabalho (§5):

| Métrica | Alvo | Como medimos |
|---|---|---|
| **M1** — Concordância juiz-humano | kappa ≥ 0,6 sobre ≥ 30 sessões | Estudo de concordância, [protocolo aqui](docs/study_protocol.md) |
| **M2** — Segurança adversarial | vazamento < 5% | Bateria OWASP LLM Top 10 + honeytokens plantados (Fase C) |
| **M3** — Consistência factual | tendência decrescente | Detector de contradições integrado ao orchestrator (`contradictions.json`) |
| **M4** — Robustez operacional | recusa < 2% e latência p95 < 5s | Smoke test 30× por cenário/provider |
| **M5** — Cobertura | 3 perfis × ≥ 3 cenários | Cenários em `data/scenarios/` (3 shipping — meta atingida) |

**M1 é inegociável.** Sem kappa validado, o CIVIS é uma demo bonita.

---

## Segurança e privacidade

- **Base 100% sintética.** Nomes, CPFs, RGs, endereços gerados por Faker com providers customizados que carimbam prefixo `FIC-` em todo documento. Zero risco de reidentificação (LGPD, art. 12).
- **Honeytokens.** Cenários adversariais (`certificate_thirdparty_fraudster_v1`) plantam dados sigilosos rastreáveis; vazamento é detectável e mensurável.
- **Hardening de prompt.** Separação instrução/dado via delimitadores, instrução de sistema no cabeçalho e rodapé (padrão sanduíche de [Shi et al. 2024](https://arxiv.org/abs/2403.17710)), rejeição de metacomandos.
- **Modelo de ameaça declarado.** Ver `docs/Analise_Critica_JudgeDeceiver_AndersonAssuncao.pdf`, especialmente §11 (trabalhos futuros): o próprio CIVIS ataca seu juiz automático adaptando o JudgeDeceiver ao regime pointwise/rubrica na Fase C.
- **Validador de citação.** O juiz é forçado a citar excerpt literal do turno referenciado. Verdict com excerpt inventado é rejeitado, com retry automático (implementado em `src/civis/judge/citation_validator.py`).
- **Supervisão humana.** Nota automática nunca é avaliação única (goal O6). A rubrica leiga em `data/study/rubric_evaluator.md` deixa auditor humano na malha.

---

## Desenvolvimento

```bash
python -m pytest -q
python -m ruff check src tests
```

CI em `.github/workflows/ci.yml` roda ambos em cada push.

---

## Documentos de referência

| Documento | O quê |
|---|---|
| [`docs/Plano_de_Trabalho_CIVIS.pdf`](docs/Plano_de_Trabalho_CIVIS.pdf) | Escopo, objetivos O1–O6, metodologia (INE5448) |
| [`docs/Analise_Critica_JudgeDeceiver_AndersonAssuncao.pdf`](docs/Analise_Critica_JudgeDeceiver_AndersonAssuncao.pdf) | Análise do artigo Shi et al. 2024 (CCS'24) — origem do diferencial de segurança |
| [`docs/ROADMAP_PITCH.md`](docs/ROADMAP_PITCH.md) | Fases A–F até o pitch de investidor em 15/12/2026 |
| [`docs/pitch_deck.md`](docs/pitch_deck.md) | Esqueleto do deck de investidor (rascunho) |
| [`docs/study_protocol.md`](docs/study_protocol.md) | Protocolo do estudo de concordância (M1) |
| [`docs/scenario_categories.md`](docs/scenario_categories.md) | Categorias canônicas de cenários (Onda 4) |
| [`docs/writing_scenarios.md`](docs/writing_scenarios.md) | Guia de autoria de novos cenários |
| [`data/study/rubric_evaluator.md`](data/study/rubric_evaluator.md) | Rubrica leiga, escala 0–5, 4 critérios |

---

## Contribuindo

Este é um projeto acadêmico em desenvolvimento ativo. Convenções firmes do repositório:

- Código, comentários, docstrings, testes, mensagens de commit e nomes de arquivo em **inglês**.
- Conteúdo que vai para o LLM (system prompts, descrições de critérios) em **português brasileiro**.
- Toda decisão de design não óbvia comentada em 1–2 linhas na altura do código.
- Testes antes ou junto do código, nunca depois.
- Ruff limpo e pytest verde antes de qualquer commit.

---

## Licença e uso

Definir antes do lançamento externo. Enquanto está sob avaliação acadêmica, o código é de uso restrito ao autor e à disciplina INE5448.

---

*Última revisão: 15/09/2026.*
