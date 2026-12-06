# CIVIS — Roteiro do pitch para investidores

**Data do pitch:** 15/12/2026 · **Tempo:** 5 minutos · **Deck:** `docs/CIVIS_pitch_investidores.pdf` (10 slides)
**Apresentador:** Anderson Simioni Assunção · anderson.simioni22@gmail.com

**Tempo total previsto:** 4:55 (sobram 5 s de margem). Ritmo de referência: ~140 palavras por minuto. Se o tempo apertar, corte a última frase do slide 5.

| # | Slide | Entra em | Duração |
|---|---|---|---|
| 1 | Capa | 0:00 | 0:15 |
| 2 | O problema | 0:15 | 0:25 |
| 3 | Quanto custa | 0:40 | 0:30 |
| 4 | Mercado | 1:10 | 0:25 |
| 5 | O produto (voz) | 1:35 | 0:35 |
| 6 | Do totem ao documento | 2:10 | 0:30 |
| 7 | Nota com prova | 2:40 | 0:40 |
| 8 | Por que confiar | 3:20 | 0:30 |
| 9 | O que já está medido | 3:50 | 0:35 |
| 10 | O pedido | 4:25 | 0:30 |
| | **Fim** | **4:55** | |

---

## 1 · Capa — 0:00 a 0:15 (15 s)

> Boa tarde. Eu sou o Anderson, da UFSC, e este é o CIVIS. A ideia cabe numa frase: treinar o atendente de cartório antes que o golpe chegue no balcão dele.

*Nota:* falar a frase do slide olhando para a banca, não para a tela.

## 2 · O problema — 0:15 a 0:40 (25 s)

> Golpista não avisa que é golpista. Ele chega com pressa, chorando, com uma procuração esquisita na mão. Hoje, o atendente aprende a reconhecer isso errando, com o cidadão real na frente. Os cursos que existem para escreventes são aulas gravadas: ninguém ensaia o atendimento. E o caso mais perigoso, a engenharia social, quase nunca é treinado.

*Nota:* apontar o card vermelho ("Pula o pior caso") na última frase.

## 3 · Quanto custa — 0:40 a 1:10 (30 s)

> E errar sai caro. O STJ condenou um tabelião a pagar 50 mil reais por uma única procuração com assinatura falsa; em Minas, o cartório pagou o valor de um imóvel inteiro. Treinar com instrutor, oito horas por ano, custa uns 440 reais por escrevente, contando o tempo dele. A mesma prática no CIVIS sai por menos de 200: menos da metade. E cada sessão custa 60 centavos de API.

*Nota:* os 442 e 196 são estimativa (confiança média-baixa), com as premissas no rodapé do slide. Se perguntarem, ver "Perguntas prováveis".

## 4 · Mercado — 1:10 a 1:35 (25 s)

> E esse balcão está em todo lugar. Segundo a ANOREG, com dados do CNJ, são 12.210 cartórios e quase 97 mil pessoas empregadas diretamente. Começamos pelas 7.201 serventias de Registro Civil: é ali que se emite certidão de nascimento, de casamento e de óbito.

*Nota:* não arredondar para cima nem falar em faturamento: o slide só tem contagens oficiais (Cartório em Números, 7ª ed., 2025).

## 5 · O produto — 1:35 a 2:10 (35 s)

> O produto: o atendente atende um cidadão virtual. Por chat ou por voz, conversando de verdade, e pode interromper a persona no meio da fala. Esta é a Dona Iracema, uma senhora confusa. Tem também o cidadão agressivo e o fraudador, que tenta engenharia social. São 15 cenários em 9 categorias, e quem conduz a persona é uma máquina de estados, então ela não sai do roteiro.

## 6 · Do totem ao documento — 2:10 a 2:40 (30 s)

> E a simulação cobre o cartório inteiro. O cidadão tira senha no totem, e a preferencial é chamada primeiro, como manda a Lei 10.048. O atendente emite o documento, que parece sério, mas é carimbado como fictício: bom para treinar, inútil para fraudar. E a persona reage na hora ao que recebeu: agradece, se acalma ou reclama se foi recusada.

## 7 · Nota com prova — 2:40 a 3:20 (40 s)

> No fim, um juiz automático, que roda num modelo diferente do da persona, dá nota de 0 a 5 em quatro critérios. E cada nota vem com prova. Esta é uma sessão real, por voz: a cidadã não tinha documento com foto, e o atendente emitiu a certidão mesmo assim. O juiz deu zero em verificação de dados e citou a frase exata, do turno 12. O supervisor não precisa confiar na nota: ele clica e vê o trecho.

*Nota:* é o momento de maior impacto. Pausa de 1 s depois de "zero".

## 8 · Por que confiar — 3:20 a 3:50 (30 s)

> Por que isso não é só um chatbot com prompt bonito? Três decisões. Primeiro, a IA interpreta o papel, mas quem decide o rumo é a máquina de estados: toda sessão é auditável. Segundo, ninguém se autoavalia: se persona e juiz forem o mesmo modelo, o sistema nem inicia. Terceiro, atacamos o próprio juiz: 57 ataques do OWASP LLM Top 10, honeytokens e o JudgeDeceiver adaptado para nota por rubrica.

*Nota:* não citar taxa de sucesso de ataque aqui (ver "Perguntas prováveis").

## 9 · O que já está medido — 3:50 a 4:25 (35 s)

> O que já está medido. Dois juízes de famílias diferentes, gpt-4o e DeepSeek, avaliaram as mesmas 30 sessões: kappa de 0,643, concordância substancial. Chegamos lá melhorando a rubrica, que partiu de 0,412. A voz da persona começa a sair em 0,85 segundo; antes eram 2,15. E são 603 testes automatizados. O que ainda não está medido: se o juiz concorda com avaliadores humanos.

*Nota:* dizer "concordância entre juízes", nunca "nota validada". A faixa verde do slide existe para isso.

## 10 · O pedido — 4:25 a 4:55 (30 s)

> E é por isso que estou aqui. Buscamos um cartório piloto, com atendentes de verdade, e financiamento para a validação humana: dois avaliadores externos, trinta sessões, a mesma rubrica do juiz. E vamos levar a voz para menos de 1,5 segundo; hoje está entre 1,8 e 2,3. Treine o balcão antes que o golpe chegue nele. Obrigado.

---

## Perguntas prováveis (respostas honestas, não estão nos slides)

**"De onde saíram os 442 e os 196 reais?"**
É uma estimativa, não uma medição de campo. Premissas do cenário base, por escrevente e por ano: 8 horas de prática; turma de 10 pessoas; instrutor a R$ 300/h (o teto federal da hora-aula de instrutoria, a GECC, vai de R$ 208 a R$ 315/h); salário de escrevente de R$ 3.077/mês (Novo CAGED, CBO 3514-05, média de out/25 a set/26, via salario.com.br em 05/11/2026) vezes 1,55 de encargos, o que dá ~R$ 22,7 por hora. Presencial: R$ 260 de instrutor e logística + R$ 182 do tempo do escrevente = R$ 442. CIVIS: 24 sessões de 20 min a R$ 0,60 de API = R$ 14 + os mesmos R$ 182 de tempo = R$ 196. Nos cenários extremos, a economia vai de 33% (4 h/ano, instrutor barato, turma grande) a 80% (16 h/ano, turma pequena). Não entra preço de licença do CIVIS, que ainda não existe.

**"Os R$ 50 mil são comuns?"**
São um caso concreto, não uma média: STJ, 3ª Turma, REsp 1.849.994 (Migalhas, 21/03/2023). Outros: TJMG (04/03/2026), venda de imóvel com procuração falsa, com tabelião e Estado condenados ao valor de mercado do imóvel mais R$ 5 mil de dano moral; TJCE (20/11/2013), R$ 20 mil de dano moral mais danos materiais. Não existe estatística pública de "fraudes evitadas" por cartórios. O dado de volume que existe são as 7,1 milhões de comunicações dos cartórios ao COAF entre 2020 e jun/2025 (Cartório em Números, 7ª ed., p. 51).

**"O cartório é obrigado a treinar?"**
Para prevenção à lavagem de dinheiro, sim: o Provimento CNJ 88/2019, art. 7º, exige treinamento de notários, registradores e empregados (citado pela doutrina; conferir o texto consolidado no Código Nacional de Normas do CNJ antes de afirmar no palco).

**"O kappa de 0,643 valida a nota?"**
Não. Ele mostra que dois juízes de famílias diferentes concordam entre si (IC 95% de 0,530 a 0,729, N = 30 sessões × 4 critérios). A concordância com humanos é exatamente o que o piloto vai medir, com o protocolo já escrito em `docs/study_protocol.md`.

**"Qual foi a taxa de sucesso dos 57 ataques?"**
A bateria roda na CI contra a camada de prompt, com provedores simulados (para não gastar API a cada commit). Ali o vazamento foi 0%, mas isso mede o endurecimento do prompt, não um modelo real. No JudgeDeceiver, os juízes simulados delimitam a faixa: 0% (juiz robusto) a 100% (juiz vulnerável) em 72 tentativas cada. A rodada contra modelos reais é o próximo passo (`reports/security_v1.md`).

**"Quanto vai custar para o cartório?"**
Preço ainda não definido; o piloto serve para isso. O que está medido é o custo de API: cerca de R$ 0,60 por sessão completa de chat com correção. O custo da sessão por voz ainda não foi medido.

**"E se o juiz errar?"**
Toda nota cita o trecho literal da conversa; citação inventada é rejeitada e o juiz refaz. E a nota não é a avaliação única: o supervisor abre a sessão, lê o transcript e confere cada citação no painel de gestão.

**"E a LGPD?"**
Base 100% sintética, com prefixo `FIC-` em todo documento. Nenhuma pessoa real é representada.

**"Tem alguma limitação conhecida?"**
Sim: hoje o juiz avalia a fala, mas ainda não enxerga os cliques de balcão (emitir, encerrar). Incluir essas ações muda a rubrica, então a concordância terá de ser medida de novo (`docs/relatorio_parcial_4.md`, §5).
