# Domínios dos códigos do item de defeito, e por que a categoria isolada engana

### `rfr_type_code` [DOC: user guide v5.1, "RfR Types"]

| Código | Nome | Definição oficial | jan/2024 [EMP] | Impresso em |
|---|---|---|---|---|
| `F` | Fail | "A test failure item" | 2.064.881 | VT30 (recusa) |
| `P` | PRS | "An item in a failing state at the point of test, repaired within one hour of the test and before the result was entered" | 277.562 | VT30 |
| `A` | Advisory | "An advisory item" | 5.428.339 | VT30 ou VT20 |
| `M` | Minor defect | "Minor defect" (não reprova) | 642.612 | VT20 |

[DOC] "Where a Test Item is of type Fail, PRS, Advisory or Manual advisory, that is the vehicle failed its
test, the description is printed on the VT30. Where a Test Item is of type Minor, Advisory or Manual advisory
only, that is the vehicle passed its test, the description is printed on the VT20."

**[EMP] Distribuição por resultado do teste (classe 4, NT):** testes `F`: A 1.551.942, F 1.942.745, M 202.513,
P 22.681 (um teste F pode conter itens PRS corrigidos e outros não); testes `P`: A 2.310.427, M 245.557;
testes `PRS`: A 282.088, M 39.317, P 240.200.


### `rfr_deficiency_category` × `rfr_type_code` × `dangerous_mark`

[DOC] Diretiva 2014/45/UE em vigor em 20/05/2018: *Dangerous* ("direct and immediate risk to road safety or …
impact on the environment": reprova), *Major* ("may prejudice the safety of the vehicle, have an impact on
the environment, put other road users at risk": reprova), *Minor* ("no significant effect on the safety of
the vehicle or impact on the environment", não reprova). Definições do manual de inspeção (Introduction) e do
user guide v5.1. `Pre-EU Directive` = RfRs anteriores a 20/05/2018.

**[EMP] Cruzamento (classe 4, jan/2024):**

| `rfr_type_code` | `rfr_deficiency_category` | Itens | `dangerous_mark` |
|---|---|---|---|
| A | Major | 2.614.610 | nulo |
| A | Dangerous | 2.317.408 | nulo |
| A | Pre-EU Directive | 273.275 | nulo (272.422) / `D` (853) |
| A | Minor | 5.563 | nulo |
| F | Major | 1.606.092 | nulo |
| F | Dangerous | 341.293 | **`D`** |
| M | Minor | 604.858 | nulo |
| P | Major | 250.736 | nulo |
| P | Dangerous | 12.520 | **`D`** |

Leitura [INF]: (i) `rfr_deficiency_category` é atributo **do código**, não do item observado: descreve a
gravidade caso o defeito esteja consumado; (ii) a **severidade efetivamente observada** deve ser derivada como
`F`+Dangerous → falha perigosa; `F`+Major → falha major; `P` → falha corrigida na hora; `M` → defeito menor
(aprova); `A` → advisory (aprova; componente "will become defective soon", blog DVSA); (iii) `dangerous_mark`
nos extratos atuais é redundante com (`rfr_type_code` ∈ {F,P}) ∧ (categoria = Dangerous), diferente do
marcador discricionário pré-2018 descrito no guia, **não são comparáveis entre períodos** [DOC+EMP]; (iv) os
15 RfRs *Pre-EU* ainda usados em 2024 são os *manual advisories* do grupo 10000 (ex.: 10003 "Child Seat fitted
not allowing full inspection of adult belt" 87.549; 10019 "Play in steering rack inner joint(s)" 65.207; 10001
"Nail in tyre" 55.492; 10005 "Coolant leak" 10.003) [EMP], parte deles descreve estado do componente, parte é
procedimental (ex.: 10021 "Items removed from driver's view prior to test").

**[EMP] Uso da taxonomia em 2024 (classe 4):** 420 RfRs Dangerous, 1.010 Major, 167 Minor e 15 Pre-EU
distintos foram efetivamente registrados (de 525/1.205/200/2.511 no lookup).


### `mot_test_rfr_location_type_id` e `rfr_loc_marker`

[DOC] "Each failure location lookup identifier specifies the location from a Lateral, Vertical and
Longitudinal perspective (when applicable)". Nas versões até 2021 o campo estava errado; nos extratos de 2024
ele é populado e coerente [EMP]: ids mais frequentes 27 Offside/Front (1.269.667), 25 Nearside/Front
(1.256.715), 1 sem localização (1.126.956), 13 Nearside/Rear (982.563), 17 Offside/Rear (973.741), 7 Front
(770.443), 9 Rear (668.392), 3 Nearside (267.299), 5 Offside (261.225). [INF] Permite distinguir, p.ex.,
desgaste assimétrico de pneu/freio por lado, potencial covariável.


### `minor_item`

[DOC] "Specifies whether an item can be classified as minor (qualifies for free partial retest)". [EMP] `Y`
apenas em RfRs Pre-EU. [INF] Conceito da lista de itens de reteste parcial gratuito
(gov.uk/getting-an-mot/retests) que deixou de ser codificado após 2018; ignorar.
