# Regras do teste: quando é exigido, reteste, PRS, abandono e advisories

### Quando o MOT é exigido

- **[DOC]** gov.uk/getting-an-mot: o veículo precisa de MOT "by either the third anniversary of its
  registration" ou "the anniversary of its last MOT, if it's over 3 years old"; "Some vehicles need to be
  tested at one year old" (táxis, ambulâncias, veículos de 9+ assentos, tabela de classes do guia).
  Periodicidade **anual** depois disso.
- **[DOC]** "You can get an MOT up to a month (minus a day) before it runs out and keep the same renewal
  date." [INF] Logo, o primeiro teste tende a ocorrer entre ~2 anos e 11 meses e 3 anos de idade, coerente
  com o pico de 64.580 testes NT no intervalo 1.065–1.095 dias de idade (vs 20.209 em 1.000–1.064 e 15.399 em
  1.096–1.125) [EMP]. A distribuição de idade no NT da classe 4 é: 0 anos 1.236; 1 ano 2.821; 2 anos 96.167; 3
  anos 152.735; 4 anos 201.558; 5 anos 198.651; 6 anos 228.590; 7 anos 241.667 [EMP].
- **[DOC]** Irlanda do Norte: "There are different rules and processes in Northern Ireland" (gov.uk); o MOT é
  operado pela **DVA** em centros estatais e exigido para "cars and motorcycles which are four years old and
  over" (nidirect). **[DOC+EMP]** O dataset cobre a **Grã-Bretanha** (o guia fala em "MOT Computerisation …
  across Great Britain"; a DVSA não tem competência na NI) e **nenhum teste tem `postcode_area = 'BT'`**
  (única área postal da NI) em jan/2024 → NI não está no dataset. Não há declaração explícita "Northern
  Ireland excluded" na página do dataset.
- **[DOC]** Idade de referência: o dataset traz `first_use_date` (não a data de registro); para veículos
  importados/usados a primeira utilização pode anteceder o registro no Reino Unido [INF].


### Reteste

- **[DOC]** gov.uk/getting-an-mot/retests: reteste **parcial gratuito** se o veículo fica na estação e é
  retestado em até **10 dias úteis**; parcial gratuito também se o veículo sai e volta **até o fim do dia útil
  seguinte** para itens de uma lista específica (34 itens: lâmpadas, espelhos, limpadores, cintos,
  rodas/pneus, etc.); parcial **com taxa** se volta em até 10 dias úteis; caso contrário, teste completo com
  taxa integral.
- **[EMP]** Em jan/2024 (classe 4): 632.237 `RT`; 613.764 têm um `NT` anterior do mesmo veículo no mês; o NT
  imediatamente anterior é `F` em 603.507 casos (ABR 1.084; P 975; ABA 30; PRS 5). Intervalo entre o último
  `F` e o `RT`: 0 dias 263.851; 1 dia 137.125; 2 d 46.507; 3 d 35.516; … 14 d 2.896; 15 d 3; nenhum acima:
  janela compatível com 10 dias úteis ≈ 14 dias corridos. Odômetro do RT é igual ao do F em 48,5% dos pares
  (mediana da diferença: 1 milha); menor em 0,6%.
- **[EMP]** 34.338 veículos de classe 4 têm > 1 `NT` no mês; padrões dominantes: `F`→`P` com 1–14 dias (9.010)
  ou > 14 dias (4.721) e `ABR`→`P` no mesmo dia (4.559). [INF] Quando o reteste completo é feito após o prazo,
  ou em outra estação, ele aparece como novo `NT`, não como `RT`.
- **[DOC]** "Derived by system, not selected by NT", `RT` é atribuído automaticamente pelo MTS.


### PRS (Pass with Rectification at Station)

- **[DOC]** Definição em [dominios-do-teste.md](dominios-do-teste.md); MOT testing guide: "If the tester decides to use the pass after
  rectification at station (PRS) facility, then they must complete the test before repairs are carried out." O
  defeito estava presente **no momento da inspeção**.
- **[DOC]** Estatísticas oficiais: "Initial failure rate = (Test Fail Results + the initial Test Fail result
  from a PRS) / Total Tests; Final failure rate = Test Fail Results / Total Tests".
- **[EMP]** No sistema atual o PRS é **um único registro** (`test_result = 'PRS'`, itens `P`): apenas 677 dos
  172.125 PRS de classe 4 têm outro `NT` no mesmo dia. Isso difere da descrição do DfT (2013) para o sistema
  antigo ("two test records are generated … one fail and one PRS").


### Abandon / Abort / Refuse

[DOC] Definições em [dominios-do-teste.md](dominios-do-teste.md) (user guide v5.1 e MOT testing guide, abbreviations). [EMP] ABR/ABA não têm
itens e 84–90% têm `test_mileage = 0`. [INF] Devem ser excluídos do denominador de exposição e de qualquer
taxa de falha, mas o `ABA` ("unsafe to continue") pode ser sinal de estado degradado, registrar como
censura/observação especial se for usado.


### Advisories e defeitos menores

- **[DOC]** Manual de inspeção (Introduction): "When an item is not sufficiently deteriorated to justify
  rejection, there may be an option to select 'advisory' to inform the presenter of this fact." Blog DVSA:
  advisories "are very similar to minor defects but rather than a component already being defective, they
  indicate a component will become defective soon."
- **[EMP]** O advisory é registrado **com o mesmo `rfr_id`** da falha correspondente, mudando só
  `rfr_type_code` para `A`, e o texto impresso vem de `rfr_advisory_text` (ex.: 31194 pneu "tread depth below
  1.6mm" ↔ "worn close to legal limit"; 30335 disco "seriously weakened" ↔ "worn, pitted or scored, but not
  seriously weakened"; 32037 pneu "tear" ↔ "slightly damaged/cracking or perishing"; 30329 pastilha "less than
  1.5 mm" ↔ "wearing thin"). Em jan/2024, 2,3 M advisories apontam para RfRs Dangerous e 2,6 M para Major.
- **[INF]** Isso torna o par (`vehicle_id`, `rfr_id`) uma **trajetória de estados** A → F (ou A → ausente, se
  reparado antes) (base direta para modelar a passagem de advisory a falha).
  Limitação: advisory é opcional e discricionário ("there may be an option"), com viés por estação/testador
  [INF].
- **[EMP]** 53% dos testes aprovados não têm nenhum item, ausência de item ≠ componente inspecionado e
  íntegro em sentido estrito; é "sem observação" [INF].
