# CIVIS — Relatório Parcial 2

**Disciplina:** INE5448 — Inteligência Artificial e Segurança da Informação  
**Semestre:** 2026.2 — UFSC  
**Aluno:** Anderson Simioni Assunção  
**Contato:** anderson.simioni22@gmail.com  
**Docente:** Prof. Custódio  
**Período coberto:** 29/09/2026 → 13/10/2026  
**Data de emissão:** 16 de novembro de 2026  
**Documento associado:** `docs/relatorio_parcial_1.md`  

---

## 1. Introdução

O relatório parcial 1 fechou as semanas 1 e 2 com as fases A a D concluídas e o componente A do estudo M1 executado (κ = 0,643, IC 95% [0,530; 0,729]). Para o período seguinte, ele previa a execução do **componente C**: amostragem manual de 10 sessões pelo coordenador, com janela anti-viés de 7 dias, liberada a partir de 06/10.

Este relatório registra o que de fato aconteceu entre 29/09 e 13/10. Foi um período de **baixa atividade de desenvolvimento**, e o item principal previsto **não foi executado**. Os dois fatos são declarados aqui, e não diluídos nos relatórios seguintes.

---

## 2. O que foi feito no período

### 2.1 Validação de uso de uma variante regional

Em 13/10 foi conduzida uma sessão completa de teste manual com o cenário `rg_urgent_sul_v1`, a variante com sotaque regional do Sul do cenário de RG urgente com usuário agressivo, introduzida na ONDA 1. A sessão usou a configuração padrão (persona `gpt-4o-mini`, juiz `gpt-4o`), teve 11 turnos com emissão de documento e terminou com veredito do juiz, detector de contradições e detector de honeytokens executados.

O objetivo foi confirmar que a variante regional funciona ponta a ponta com o pipeline completo, e não apenas nos testes unitários do bloco de sotaque. A sessão está preservada em `data/sessions/2026-10-13_183913/`.

### 2.2 Primeiro rascunho do pitch deck

Também em 13/10 foi produzido um primeiro rascunho do deck do pitch com auxílio de uma ferramenta generativa externa (`docs/CIVIS - Pitch Deck Document.pdf`). Na revisão, o rascunho foi considerado insuficiente para o pitch: narrativa genérica e números do estudo mal aproveitados. Ele foi mantido apenas como referência, e o deck será refeito a partir dos artefatos do repositório.

---

## 3. Componente C do estudo M1: não executado

### 3.1 Situação

A avaliação manual das 10 sessões **não foi realizada no período**. O protocolo (`docs/study_protocol.md`, v2.0) não sofreu alteração, e o resultado do componente A continua sendo o único dado de concordância disponível.

Isso tem uma consequência metodológica que precisa ficar explícita: **o κ = 0,643 mede a concordância entre dois juízes automáticos de famílias distintas, não entre o juiz e um ser humano.** Até o componente C ser executado, a nota automática do CIVIS está validada quanto à consistência entre modelos, mas não quanto ao alinhamento com o julgamento humano.

### 3.2 Por que isso não foi substituído por outra coisa

Seria possível preencher a lacuna com uma terceira opinião automática ou com uma estimativa. Nenhuma das duas substitui o componente C: um terceiro modelo mede de novo a concordância entre modelos, e uma estimativa não é um dado. O componente fica registrado como pendente até ser executado conforme o protocolo.

### 3.3 Condições para a execução

- A janela anti-viés de 7 dias está cumprida, já que as 30 sessões foram geradas em 17 e 18/09 (campo `created_at` dos metadados).
- A amostra é sorteada com semente fixa e balanceada entre os três cenários (4 confusa, 3 fraudador, 3 agressivo), para que qualquer pessoa reproduza a mesma seleção.
- A leitura é **cega**: o avaliador vê apenas a transcrição e a rubrica leiga (`data/study/rubric_evaluator.md`), nunca as notas dos juízes.
- A análise compara o coordenador separadamente com cada juiz (gpt-4o e DeepSeek R1), usando o mesmo `scripts/compute_kappa.py` do componente A.

---

## 4. Riscos

1. **Validação humana ausente.** Este é o principal risco do projeto neste ponto. Se o componente C não for executado até o relatório final, o trabalho deverá apresentar a nota automática como "consistente entre modelos", e não como "alinhada ao julgamento humano".
2. **Divergência no componente C.** Se o coordenador discordar sistematicamente dos dois juízes, a resposta prevista pelo protocolo é iterar a rubrica, como foi feito na passagem da v1 para a v2 no componente A, e não ajustar o limiar.

---

## 5. Referências

- **Landis, J. R., & Koch, G. G.** (1977). *The measurement of observer agreement for categorical data.* Biometrics, 33(1), 159–174.
- Protocolo do estudo M1 (v2.0): `docs/study_protocol.md`.
- Relatório do componente A: `reports/study_v2_report.md`.

---

*Documento vivo. Próxima entrega parcial: relatório 3 (13/10 → 10/11).*
