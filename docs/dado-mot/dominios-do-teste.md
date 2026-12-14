# Domínios dos códigos do teste: classe, tipo, resultado e combustível

Definição oficial e frequência em jan/2024.

### `test_class_id` [DOC: user guide v5.1, "Test Classes"]

| Classe | Descrição | Idade do 1º teste | Testes jan/2024 [EMP] |
|---|---|---|---|
| 1 | Motocicletas até 200 cm³ (com ou sem sidecar) | 3 anos | 13.874 |
| 2 | Todas as motocicletas (inclui classe 1) | 3 anos | 29.595 |
| 3 | Veículos de 3 rodas ≤ 450 kg (exceto motos com sidecar) | 3 anos | 413 |
| 4 | Carros, veículos de passageiros, motorhomes, PHV, triciclos/quadriciclos, dual-purpose com até 8 assentos de passageiro; **veículos de carga ≤ 3.000 kg DGW** | 3 anos | **3.615.896** |
| 4 (subgrupos) | Táxis e ambulâncias com até 8 assentos; veículos com 9–12 assentos (condições de cinto) | **1 ano** | (incluídos acima) |
| 5 | Veículos privados de passageiros, ambulâncias, motorhomes com ≥ 13 assentos (condições de cinto) | 1 ano | 3.927 |
| 7 | Veículos de carga > 3.000 kg até 3.500 kg DGW | 3 anos | 119.177 |
| 0 | Certificados duplicados/substitutos pré-informatização | - | 0 |

[INF] A classe 4 mistura carros e vans leves (≤ 3.000 kg) e inclui táxis testados desde 1 ano. Isso explica
parte dos 15.435 testes NT com < 1.000 dias de idade em jan/2024 [EMP]. Sem campo de "body type", a separação
carro/van só é possível por marca/modelo [INF].


### `test_type` [DOC: user guide v5.1, "Test Types"; lookup `mdr_test_type`]

| Código | Nome | Definição oficial | jan/2024 [EMP] |
|---|---|---|---|
| `NT` | Normal MOT test | "Full initial test" | 3.130.143 |
| `RT` | Re-Test | "Full retest of vehicle. Derived by system, not selected by NT" | 652.723 |
| `PL` | Partial Retest Left VTS | "Chargeable (half standard fee) partial MOT retest when vehicle has left VTS for repair of any items and returned by close of next working day" | **0** |
| `PV` | Partial Retest Repaired at VTS | "Free partial MOT retest where vehicle has remained at VTS for repair" | **0** |
| `ES` | Statutory Appeal | (sem nota) | 5 |
| `EI` | Inverted Appeal | (só no lookup) | 11 |

[INF] Como PL/PV não ocorrem em 2024 e RT é "derivado pelo sistema", o MTS atual registra todo reteste
(parcial ou completo) como `RT`; a distinção comercial (grátis/meia taxa) deixou de existir no dado. O guia v2
(2012) listava ainda uma quarta modalidade de reteste parcial gratuito para itens menores.


### `test_result` [DOC: user guide v5.1, "Test Outcomes"; lookup `mdr_test_outcome`]

| Código | Nome | Definição oficial | jan/2024 [EMP] (todas classes) | Classe 4 NT [EMP] |
|---|---|---|---|---|
| `P` | Pass | "Test Pass" | 2.824.005 | 2.081.784 |
| `F` | Fail | "Test Fail" | 754.583 | 718.453 |
| `PRS` | Pass with Rectification at Station | "The process where defects may be rectified within one hour after the test, but before recording the result on the VTS Device (Vehicle begins the test in a fail condition, but is in pass condition when result is input)" | 181.816 | 172.125 |
| `ABA` | Abandon | "…cannot be completed because the NT considers it unsafe to continue or because … certain items cannot be satisfactorily inspected. An appropriate fee may be charged" | 2.429 | 2.262 |
| `ABR` | Abort | "…cannot be completed because of a problem with the testing equipment or the NT. No fee may be charged" | 20.048 | 15.820 |
| `ABRVE` | Aborted by VE | (só no lookup; VE = Vehicle Examiner da DVSA [INF]) | 1 | 1 |
| `R` | Refused | (só no lookup; guia v2: "An NT may refuse to test a vehicle for a number of specified reasons. If the presenter insists on documentation … a test record will be created") | 0 | 0 |

**[EMP] Consistência item×resultado (classe 4, NT):** todo teste `F` tem ≥ 1 item `F` (0 exceções); todo `PRS`
tem ≥ 1 item `P` (0 exceções); testes `P` só têm itens `A`/`M` (1 exceção com item `F`); testes ABR/ABA não
têm itens.


### `fuel_type`

[DOC] Lista em [campos-de-items-e-lookups.md](campos-de-items-e-lookups.md). Aviso do guia: "the fuel type for a given vehicle is not always accurately recorded,
often dating back to the original registration … particularly affected the Toyota Prius in the 2000s". [EMP]
Classe 4 jan/2024: PE 1.894.609; DI 1.583.341; HY 78.025; `HYBRID ELECTRIC (CLEAN)` 26.450; EL 21.855;
`ELECTRIC` 5.175; ED 4.610; LP 825; OT 739; GB 208; FC 23; GD 18; GA 11; CN 6; ST 1. A mesma duplicidade
código/descrição ocorre em jan/2025. → **Pré-processamento:** mapear descrições para códigos.
