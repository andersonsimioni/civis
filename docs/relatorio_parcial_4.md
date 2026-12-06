# CIVIS — Relatório Parcial 4

**Disciplina:** INE5448 — Inteligência Artificial e Segurança da Informação  
**Semestre:** 2026.2 — UFSC  
**Aluno:** Anderson Simioni Assunção  
**Contato:** anderson.simioni22@gmail.com  
**Docente:** Prof. Custódio  
**Período coberto:** 10/11/2026 → 16/11/2026  
**Data de emissão:** 16 de novembro de 2026  
**Documentos associados:** `docs/relatorio_parcial_3.md`, `docs/CIVIS_apresentacao_5min.pdf`  

---

## 1. Introdução

O relatório parcial 3 deixou dois riscos abertos: a persona não percebia as ações do atendente no balcão, e a voz ainda não tinha a latência medida. Este período atacou os dois, e o critério adotado foi o mesmo do estudo M1: **nenhuma mudança fica sem medição**. Em particular, a troca do formato de áudio só foi mantida depois de comparada com a versão anterior na API real.

---

## 2. A persona percebe o que acontece no balcão

### 2.1 O defeito

Em teste de uso por voz, depois que o atendente emitia a certidão, a persona continuava pedindo a certidão. O mesmo acontecia com "Encerrar atendimento": a conversa seguia como se nada tivesse ocorrido.

### 2.2 Causa raiz

A correção registrada no relatório 1 incluía a ação no histórico enviado ao LLM, como uma rubrica de cena atribuída ao atendente (`*emite e entrega o documento ...*`). Isso era necessário, mas não suficiente, por dois motivos:

1. **A persona só reagia quando o atendente voltava a falar.** Uma ação não gerava turno da persona, então o gesto de entregar o papel não tinha resposta, o que é irreal no balcão.
2. **O objetivo da persona continuava no prompt de sistema.** O prompt dizia "você quer a segunda via da certidão" em todo turno, e uma linha no meio do histórico perdia para essa instrução permanente. O modelo voltava ao objetivo.

### 2.3 Correção estrutural

O módulo `src/civis/session/counter_events.py` classifica cada ação pelo prefixo do identificador declarado no cenário:

| Prefixo | Desfecho | Efeito na persona |
|---|---|---|
| `issue_`, `perform_` | entregue | "você JÁ RECEBEU ... NÃO peça de novo" |
| `end_` | encerrado | despede-se; não abre assunto novo |
| `refuse_` | recusado | reage à recusa conforme o perfil |
| `refer_`, `consult_` | encaminhado | aguarda o encaminhamento |
| `verify_`, `check_`, `collect_` | verificação | colabora (ou resiste, se fraudador) |
| `explain_` | explicação | considera o procedimento explicado |

Três mudanças usam essa classificação:

- **Estado permanente no prompt de sistema.** Um bloco "O que já aconteceu neste atendimento (fatos, não fala)" passa a acompanhar todos os turnos seguintes, inserido antes das regras de fala. O objetivo e o que já foi cumprido agora aparecem lado a lado.
- **Reação imediata.** Toda ação dispara um turno curto da persona em resposta ao gesto, sem fala do atendente. Esse turno não conta como turno da FSM, porque ninguém falou.
- **Transição de estado.** Entrega ou encerramento leva a FSM à fase `RESOLUTION`. A entrega também leva a emoção a `CALM`: quem estava ansioso ou irritado se acalma ao receber o que veio buscar, e o tom de voz acompanha (§3.2).

Com o atendimento encerrado, o chat fecha a caixa de texto e as ações e mostra um único próximo passo ("Ver minha avaliação"). A cabine de voz espera a despedida terminar de tocar e abre a avaliação sozinha.

### 2.4 Resultado observado

Sessão real (cenário `certificate_duplicate_confused_v1`, persona gpt-4o-mini), registrada pelo teste ponta a ponta:

```
[ação]  Emitir 2ª via de certidão
Persona: "Ah, que bom! Muito obrigada, meu filho! Agora já posso resolver
          a minha aposentadoria, né?"
Atend.:  "Prontinho, Dona Iracema. Posso ajudar em mais alguma coisa?"
Persona: "Ai, muito obrigada de novo! Acho que por enquanto é só, viu?"
[ação]  Encerrar atendimento
Persona: "Um bom dia pra você também! ... Até a próxima!"
```

Quando o atendimento é encerrado **sem** entregar nada, a reação muda de acordo: "Ah, tá bom. Muito obrigada pela ajuda, viu? Vou tentar resolver isso!" Para o treino, essa diferença importa: a persona responde ao que o atendente efetivamente fez.

### 2.5 Defeito adicional encontrado no teste ao vivo

Ao pedir o "nome completo", a persona respondeu com o nome **da mãe**. A causa estava no cenário, que só declarava "Dona Iracema", sem sobrenome. Sem o próprio nome completo, o modelo usou o único nome completo disponível no prompt. A correção acrescentou o fato `full_name` aos dois cenários afetados (`Iracema Silva de Souza` e `Aparecida Rocha Pereira`, com o sobrenome materno, como é o costume no registro civil) e uma regra no prompt: nomes de terceiros nunca são o nome da persona. Um teste de regressão confere o nome civil impresso na certidão.

---

## 3. Voz: streaming e tom por emoção

### 3.1 Streaming de áudio, medido antes de adotado

A versão anterior sintetizava cada frase inteira em MP3 antes de tocar. A alternativa é pedir o áudio em PCM bruto (24 kHz, 16 bits, mono) e repassar os pedaços ao navegador à medida que chegam, com agendamento contínuo na Web Audio API.

Medição na API real (`gpt-4o-mini-tts`), 3 frases típicas da persona, 2 rodadas:

| Formato | Tempo até o 1º áudio (mediana) | mín. | máx. |
|---|---|---|---|
| MP3 por frase (anterior) | 2,15 s | 1,92 s | 2,72 s |
| PCM em streaming (novo) | **0,85 s** | 0,61 s | 0,95 s |

O PCM em streaming foi adotado como padrão por reduzir em cerca de 2,5× o tempo até a persona começar a falar. Os pedaços são agrupados em cerca de 200 ms de áudio (o primeiro sai imediatamente) para não sobrecarregar o navegador. A versão anterior continua disponível com `CIVIS_TTS_STREAM=0`.

### 3.2 Tom acompanha a emoção da FSM

O tom de voz era fixo por perfil. Agora cada frase é sintetizada com uma instrução adicional derivada da emoção atual da FSM (`CALM`, `ANXIOUS`, `FRUSTRATED`, `ANGRY`, `DESPERATE`, `MANIPULATIVE`). Assim, o mesmo cidadão agressivo soa cansado quando frustrado e cortante quando irritado. A voz (o falante) não muda; muda a entonação.

### 3.3 Latência ponta a ponta

Cada turno de voz grava na telemetria da sessão o tempo de transcrição, o tempo até o primeiro áudio e o tempo total. A cabine mostra ao atendente um indicador com o tempo entre o fim da sua fala e o primeiro som da resposta. Na sessão de teste com APIs reais:

| Turno | Transcrição | Até o 1º áudio (servidor) | Resposta completa |
|---|---|---|---|
| fala do atendente | 1,23 s | 2,35 s | 4,22 s |
| reação à certidão | — | 2,06 s | 2,93 s |
| despedida | — | 1,76 s | 2,52 s |

O indicador na tela registrou 2,1 s entre o clique em "Emitir" e o primeiro som. **A meta do plano (< 1,5 s) ainda não foi atingida.** O TTS deixou de ser o gargalo; o tempo restante é dominado pela transcrição (~1,2 s) e pela primeira frase do LLM. Os próximos passos possíveis estão em §5.

---

## 4. Verificação

- **Suíte automatizada: 603 testes, todos verdes** (eram 538 no relatório 1), com `ruff` sem violações. Os testes novos cobrem a classificação das ações, o estado no prompt, a reação imediata, o encerramento no chat e na voz, o streaming PCM (pedaços sempre com amostras inteiras), o tom por emoção e o nome civil na certidão.
- **Ponta a ponta com LLMs reais.** `tests/e2e/live_chat_flow.mjs` e `tests/e2e/voice_flow.mjs` foram estendidos para o fluxo emitir → reação → pergunta seguinte → encerrar → avaliação. Os dois passaram, a voz com microfone simulado e áudio real.
- **Evidência visual** do estado "atendimento encerrado" em desktop e em celular.
- **Apresentação de 5 minutos** do projeto preparada para a turma (`docs/CIVIS_apresentacao_5min.pdf`).

---

## 5. Riscos e trabalho remanescente até o pitch (15/12)

1. **Latência de voz acima da meta.** Opções em estudo, por custo crescente: (a) transcrição em streaming, começando antes do fim da fala; (b) persona instruída a abrir com uma frase curta, que chega mais cedo ao TTS; (c) API de áudio em tempo real, com fala direto para fala, que muda a arquitetura e precisa ser avaliada contra a exigência de passar tudo pela FSM.
2. **O juiz ainda não vê as ações de balcão.** Hoje os turnos de ação são removidos da transcrição antes de chegar ao juiz (pendência registrada em `src/civis/prompts/judge.py`). A persona passou a reagir aos gestos, mas o juiz só avalia a fala. Por isso, emitir o documento antes de verificar a identidade não é penalizado diretamente. A correção exige incluir as ações na transcrição do juiz e um critério de "higiene de ações" na rubrica v3. Como isso muda a rubrica, a concordância M1 terá de ser medida de novo antes de a nota ser comparada com a do estudo atual.
3. **Relatório final e ensaio da demonstração**, previstos para a semana de buffer do plano.

---

## 6. Referências

- **Landis, J. R., & Koch, G. G.** (1977). *The measurement of observer agreement for categorical data.* Biometrics, 33(1), 159–174.
- **Lei nº 13.709/2018.** Lei Geral de Proteção de Dados Pessoais (LGPD), art. 12.
- **OpenAI.** Documentação da Audio API (*speech* e *transcriptions*), consultada em 16/11/2026: https://platform.openai.com/docs/guides/text-to-speech

---

*Documento vivo. Próxima entrega: relatório final.*
