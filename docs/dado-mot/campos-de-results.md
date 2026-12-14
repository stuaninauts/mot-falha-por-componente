# Campos do arquivo de resultados (`test_result`)

### `test_result` (extrato mensal)

Fonte da definição: user guide v5.1, seção "Vehicle Test Result" [DOC]; colunas adicionais dos extratos
marcadas [INF]/[EMP].

| Coluna | Tipo (guia / extrato) | Domínio | Significado oficial | Observações para modelagem |
|---|---|---|---|---|
| `test_id` | Integer(10) / BIGINT | único | "Unique Identifier for a test", chave primária [DOC] | Chave de junção com `test_item`. |
| `vehicle_id` | Integer(10) / BIGINT | inteiro | "Unique Identifier for a vehicle", "based upon the Registration and VIN" [DOC]; na v2 (2012) era "based upon the VIN", nulo se VIN inválido [DOC] | Permite reconstruir trajetória. Sem nulos em jan/2024 [EMP]. Persistência entre anos: ver [odometro-e-identificadores.md](odometro-e-identificadores.md). |
| `test_date` | Date / DATE | 2024-01-01..31 | Data do teste [DOC] | Extrato é ISO (`YYYY-MM-DD`), diferente do `DD-MM-YYYY` do guia [EMP]. |
| `test_class_id` | Character(2) / VARCHAR | 1, 2, 3, 4, 5, 7 (0 histórico) | Classe do veículo (ver [dominios-do-teste.md](dominios-do-teste.md)) [DOC] | Filtrar `= '4'` para carros/vans leves ≤ 3.000 kg. Chave de junção com `item_detail`/`item_group` (RfR é específico por classe). |
| `test_type` | Character(2) / VARCHAR | NT, RT, ES, EI (lookup: + PL, PV) | Tipo de teste (ver [dominios-do-teste.md](dominios-do-teste.md)) [DOC] | Análises oficiais usam só `NT` [DOC]. |
| `test_result` | Character(5) / VARCHAR | P, F, PRS, ABA, ABR, ABRVE (lookup: + R) | Desfecho (ver [dominios-do-teste.md](dominios-do-teste.md)) [DOC] | Estatísticas oficiais usam P, F, PRS [DOC]. |
| `test_mileage` | Integer(7) / BIGINT | 0..999.999 | "Mileage recorded at point of test. Zero or blank in the file means it was not possible to obtain a reading or none was taken e.g. an aborted test" [DOC] | Em **milhas**; km convertidos ×0,6213711922 a partir do dataset 2022 [DOC]. Sem nulos; 0 em 0,14% dos P, 0,39% dos F, 90% dos ABR [EMP]. Ver [odometro-e-identificadores.md](odometro-e-identificadores.md). |
| `postcode_area` | Character(2) / VARCHAR | 118 áreas GB + `XX` | "Test Location", região de alto nível; regiões com < 5 estações ativas agregadas em `XX` [DOC] | É o local da **estação**, não a residência do dono [INF]. Nenhuma área `BT` (Irlanda do Norte) [EMP]. `XX` = 276 testes [EMP]. |
| `make` | Character(50) / VARCHAR | texto | "Vehicle make", vindo do "DVSA's vehicle dataset"; sem registro válido → `UNCLASSIFIED` [DOC] | `UNCLASSIFIED` em 6 testes de classe 4 [EMP]. |
| `model` | Character(50) / VARCHAR | texto | "Vehicle model" [DOC] | `UNCLASSIFIED` em 4.510 testes de classe 4 [EMP]. Cauda longa de variantes exige normalização. |
| `colour` | Character(16) / VARCHAR | texto | "as entered or validated by the tester" [DOC] | Irrelevante para falha; possível *proxy* de segmento [INF]. |
| `fuel_type` | Character(2) / VARCHAR | ver [dominios-do-teste.md](dominios-do-teste.md) | Código de combustível [DOC] | Extratos misturam código (`HY`, `EL`) e descrição (`HYBRID ELECTRIC (CLEAN)`, `ELECTRIC`) [EMP]. Codificação histórica imprecisa para híbridos (Prius) [DOC]. |
| `cylinder_capacity` | Integer(10) / VARCHAR | cm³ | Cilindrada [DOC] | Nulo/zero em 97% dos `EL` [EMP]. |
| `first_use_date` | Date / VARCHAR | data | "Vehicle Date of First Use" [DOC] | Data desconhecida → DVLA atribui **01/01/1971** [DOC] (8 casos em classe 4 jan/2024 [EMP]); mínimo observado `1010-03-01` [EMP]; nenhum caso > `test_date` [EMP]. Base do cálculo de idade. |
| `completed_date` | - / VARCHAR (ISO 8601 com `Z`) | timestamp | Não documentado no guia v5.1 | [INF] instante de conclusão/registro no MTS. Mesmo dia de `test_date` em 100% da classe 4 [EMP]. Útil para ordenar testes do mesmo veículo no mesmo dia. |
