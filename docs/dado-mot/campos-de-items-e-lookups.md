# Campos do arquivo de itens e das tabelas de lookup

### `test_item` (extrato mensal)

Fonte: user guide v5.1, "Vehicle Test Item" [DOC]. Nomes de coluna do extrato diferem do guia (`RfR Type` →
`rfr_type_code`; `Location ID` → `mot_test_rfr_location_type_id`; `D Mark` → `dangerous_mark`) [INF;
confirmado pelo conteúdo, EMP].

| Coluna | Tipo | Domínio | Significado oficial | Observações para modelagem |
|---|---|---|---|---|
| `test_id` | BIGINT | - | Referência ao teste [DOC] | Um teste tem 0..n itens. 53% dos testes aprovados (P) não têm item algum [EMP]. |
| `rfr_id` | Integer(4) / BIGINT | - | "Reason for Rejection ID" [DOC] | Junção com `item_detail` por (`rfr_id`, `test_class_id` do teste). 254 itens de jan/2024 sem correspondência para sua classe [EMP]. |
| `rfr_type_code` | Character(1) / VARCHAR | F, P, A, M | Tipo do item (ver [dominios-do-item.md](dominios-do-item.md)) [DOC] | Estado observado do componente. |
| `mot_test_rfr_location_type_id` | Integer(4) / BIGINT | 1..257 (ímpares) | Referência à tabela de localização (lateral/longitudinal/vertical) [DOC] | 60 valores distintos em jan/2024; `1` = sem localização [EMP]. Errado até o dataset 2021 [DOC]. |
| `dangerous_mark` | Character(1) / VARCHAR | `D` ou nulo | "Dangerous Item Marker: Up to 19th May 2018, where a tester could choose to denote that a failure item was dangerous" [DOC] | **Nos extratos de 2024 está preenchido**: `D` em 372.468 itens = exatamente os itens F/P cuja categoria é *Dangerous* (+ 853 advisories Pre-EU) [EMP]. Ou seja, o guia está desatualizado: hoje é flag derivada da categoria UE [INF]. |
| `completed_date` | TIMESTAMP TZ | - | Não documentado no guia | Redundante com o teste [INF]. |


### `item_detail` (lookup)

Fonte: user guide v5.1, "Test Item Detail" [DOC]. 21.105 linhas; 4.441 para classe 4 [EMP].

| Coluna | Tipo | Domínio | Significado oficial | Observações para modelagem |
|---|---|---|---|---|
| `rfr_id` | Integer(4) | - | ID do RfR; PK com `test_class_id` [DOC] | O mesmo `rfr_id` pode existir para várias classes. |
| `test_class_id` | Character(2) | 1..7 | Classe [DOC] | - |
| `test_item_id` | Integer(4) | - | Pai imediato em `item_group` [DOC] | Nível mais fino de componente. |
| `minor_item` | Character(1) | Y/N | "Specifies whether an item can be classified as minor (qualifies for free partial retest)" [DOC] | Só `Y` em 554 RfRs *Pre-EU Directive*; `N` em todos os pós-2018 [EMP] → em dados atuais é inútil [INF]. |
| `rfr_deficiency_category` | Character(2) no guia; texto no CSV | `Pre-EU Directive`, `Minor`, `Major`, `Dangerous` | "EU category: PE to 19th May 2018; MI Minor; MA Major; D Dangerous" [DOC]. Campo adicionado a partir do dataset 2022; ausente em 2018–2021 [DOC] | Categoria **do RfR se registrado como falha**; não é a severidade observada (ver [dominios-do-item.md](dominios-do-item.md)). Classe 4: Pre-EU 2.511, Major 1.205, Dangerous 525, Minor 200 [EMP]. |
| `rfr_desc` | Character(250) | texto | "RfR Short Description: Text printed on VT30 test failure document" [DOC] | Texto da falha. |
| `rfr_loc_marker` | Character(1) | Y/N | "Specifies whether further location details are required against this item" [DOC] | 2.222 Y / 2.219 N na classe 4. Na prática, 1,28 M itens com marker `N` trazem localização ≠ 1 e 170 k com `Y` trazem `1` [EMP] → não usar como filtro rígido. |
| `rfr_insp_manual_desc` | Character(500) | texto | Descrição do manual de inspeção [DOC] | Útil para agregação semântica de componentes. |
| `rfr_advisory_text` | Character(250) | texto | "Text printed for type 'A' Test Items on Advisory Notice" [DOC] | Presente em 347/1.205 Major, 24/525 Dangerous, 979/2.511 Pre-EU, 24/200 Minor (classe 4) [EMP]. Exemplo: rfr 31194 desc "tread depth below requirements of 1.6mm" (Dangerous) ↔ advisory "worn close to legal limit/worn on edge" [EMP]. |
| `test_item_set_section_id` | Integer(4) | - | Item de topo (seção) em `item_group` [DOC] | Atalho para o nível "sistema". |


### `item_group` (lookup)

Fonte: user guide v5.1, "Test Item Group" [DOC]. 4.144 linhas; topo de cada classe é `Vehicle` com
`test_item_id = 0` [DOC].

| Coluna | Tipo | Significado | Observações |
|---|---|---|---|
| `test_item_id` | Integer(4) | ID do grupo; PK com classe [DOC] | - |
| `test_class_id` | Character(2) | Classe [DOC] | - |
| `parent_id` | Integer(4) | Pai na hierarquia [DOC] | `0` para os grupos de topo. |
| `test_item_set_section_id` | Integer(4) | Item de topo [DOC] | - |
| `item_name` | Character(100) | Nome do grupo [DOC] | - |

**[EMP] Hierarquia da classe 4:** 30 grupos de topo, profundidade até 5 níveis (1 → 30 → 222 → 449 → 191 → 43
nós). Há **duas taxonomias paralelas**: a legada (ids 501–5800: *Lamps, Reflectors and Electrical Equipment*,
*Steering*, *Suspension*, *Brakes*, *Tyres*, *Road Wheels*, *Seat Belts…*, *Body, Structure and General
Items*, *Exhaust, Fuel and Emissions*, *Driver's View of the Road*, *Driving Controls and Speed Limiters*,
*Registration Plates and VIN*, *Items Not Tested*, 9000 *Motor tricycles and quadricycles*), a da Diretiva
2014/45/UE (ids 20000+: *Identification of the vehicle*, *Brakes*, *Steering*, *Visibility*, *Lamps,
reflectors and electrical equipment*, *Suspension*, *Body, chassis, structure*, *Speedometer and speed
limiter*, *Seat belts and SRS*, *Noise, emissions and leaks*, *Buses and coaches supplementary tests*, *Seat
belt installation check*, *Road Wheels*, *Tyres*) e o grupo 10000 *Non-component advisories*. Em jan/2024,
itens F/P só ocorrem nas seções 20000+; volume (classe 4, NT): Lamps 555.626; Suspension 426.772; Brakes
363.046; Tyres 271.717; Visibility 178.413; Body 139.750; Noise/emissions 127.342; Steering 75.818; Seat belts
36.697; Road wheels 15.910; Identification 14.130 [EMP]. As seções 20000+ correspondem às seções 0–10 do
manual de inspeção [DOC].


### Lookups `mdr_*`

| Arquivo | Conteúdo [DOC] |
|---|---|
| `mdr_test_outcome` | `ABA` Abandoned; `ABR` Aborted; `ABRVE` Aborted by VE; `F` Failed; `P` Passed; `PRS` Pass with Rectification at Station; `R` Refused |
| `mdr_test_type` | `EI` Inverted Appeal; `ES` Statutory Appeal; `NT` Normal Test; `PL` Partial Retest Left VTS; `PV` Partial Retest Repaired at VTS; `RT` Re-Test |
| `mdr_fuel_types` | `CN` CNG; `DI` Diesel; `ED` Electric Diesel; `EL` Electric; `FC` Fuel Cells; `GA` Gas; `GB` Gas Bi-Fuel; `GD` Gas Diesel; `HY` Hybrid Electric (Clean); `LN` LNG; `LP` LPG; `OT` Other; `PE` Petrol; `ST` Steam |
| `mdr_rfr_location` | 129 ids (ímpares 1..257) × (`lateral`: Nearside/Offside/Centre/Central/Inner/Outer e combinações; `longitudinal`: Front/Rear; `vertical`: Upper/Lower/Inner/Outer). Exemplo do guia: id 10 = Offside/Rear/Outer, mas o id 10 **não existe** no lookup (ids são ímpares); id 19 = Offside/Rear/Outer [EMP] |
