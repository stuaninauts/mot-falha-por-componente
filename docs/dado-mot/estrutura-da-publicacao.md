# Estrutura da publicação do MOT: que arquivos existem e como se ligam

Legenda das marcas: `[DOC]` = documentação oficial; `[EMP]` = verificado no dado; `[INF]` = inferência. Os números `[EMP]` vêm de uma consulta sobre o mês de janeiro de 2024, salvo indicação contrária.

**[DOC]** O dataset contém "todos os testes MOT e resultados, incluindo marca e modelo, leitura do odômetro e
razões de falha, desde a informatização do sistema em 2005". A informatização só se completou em
**01/04/2006**, portanto 2005–mar/2006 é incompleto (user guide v5.1). Só entram testes "para os quais uma
aprovação válida era um desfecho possível". Registros com `test_class_id = 0` são certificados
duplicados/substitutos de testes pré-informatização (não ocorrem em jan/2024 [EMP]).

**[DOC]** Duas famílias de arquivos coexistem no portal DVSA:

| Família | Nome | Formato | Período |
|---|---|---|---|
| Anual (formato do guia v5.1) | `dft_test_result_<ano>.zip`, `dft_test_item_<ano>.zip`, `MOT testing data results (2024).zip` | pipe `|`, sem `completed_date` | 2005–2024 (2005–2021 no data.gov.uk/DfT) |
| Extratos mensais | `dft_test_result_extracts_<ano>.zip` → 12 arquivos `dft_test_result_extract_YYYYMM.csv`; idem `dft_test_item_extracts_<ano>.zip` | CSV vírgula, com `completed_date` | 2024, 2025 (adicionados 22/06/2026) |

**[EMP]** O repositório usa os extratos mensais: `data/raw/mot/mot_results_202401.csv` =
`dft_test_result_extract_202401.csv` (424 MB) e `mot_items_202401.csv` = `dft_test_item_extract_202401.csv`
(397 MB). O ZIP de 2024 tem 12 entradas de 304–475 MB cada (listagem via range request).

**[DOC]** Revisões conhecidas: dataset 2017 revisado em jun/2022 (testes faltantes); dataset 2022 revisado em
dez/2023 (código de `fuel_type`); a partir do dataset 2022 o `location id` passou a estar correto (estava
errado até 2021) e as leituras em km foram convertidas para milhas (não retroativo).

**[EMP]** O extrato de resultados de jan/2024 tem 3.782.882 testes e 3.111.975 `vehicle_id` distintos (nenhum
nulo); o de jan/2025 tem 3.738.190 testes e 3.097.869 veículos. O extrato de itens usado cobre **somente
jan/2024** (8.413.394 itens; apenas 20 itens sem teste correspondente no extrato de resultados, com
`completed_date` entre 01 e 31/01/2024).
