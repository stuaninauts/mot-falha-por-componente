# Odômetro e identificadores: unidade, ausência e como o `vehicle_id` é construído

### Odômetro

- **[DOC]** `test_mileage` é "as entered or validated by the tester"; "Zero or blank … means it was not
  possible to obtain a reading or none was taken e.g. an aborted test". "Prior to 2022, this sometimes holds a
  value that is actually kilometres rather than miles. For the 2022 data set, where the odometer reading is in
  kilometres, it has been multiplied by 0.6213711922 … This correction has not been applied to earlier data
  sets." → **Não há indicador de unidade** no dataset anonimizado; para 2022+ a unidade é milhas; para ≤ 2021
  há contaminação por km sem marcação.
- **[DOC]** O MTS registra internamente `odometerUnit` (mi/km) e `odometerResultType` (READ, UNREADABLE,
  NO_ODOMETER), segundo a documentação da MOT history API, mas esses campos **não são expostos** no dataset
  anonimizado; UNREADABLE/NO_ODOMETER aparecem como 0 [INF].
- **[DOC]** Desde 2023 o MTS compara a leitura com testes anteriores e exige confirmação quando igual ou muito
  diferente; ~4% dos testes geraram alerta e 42% deles foram corrigidos (blog DVSA, 19/04/2023). Correção
  posterior só em 28 dias (MOT testing guide, H).
- **[DOC]** Metodologia DfT (2013) para intervalos: excluir PRS (no sistema antigo), pares com > 100.000
  mi/ano, negativos, zeros, intervalos < 90 dias e veículos < 3,5 anos no 2º teste; reconhece erros de dígito
  faltante/extra e *clocking*.
- **[EMP]** Classe 4, NT, P/F/PRS, `test_mileage > 0`: percentis 0,1% 2.839; 1% 8.999; 5% 18.432; mediana
  69.575; 95% 162.087; 99% 214.492; 99,9% 308.512; máximo 999.999 (10 ocorrências, claramente *placeholder*);
  615 leituras > 400.000. Zeros: 0,14% dos P, 0,39% dos F, 0,22% dos PRS, 90% dos ABR. Testes P com odômetro 0
  concentram-se em veículos de 13–18 anos [EMP]; [INF] odômetros analógicos ilegíveis/quebrados.


### Anonimização e identificadores

- **[DOC]** `vehicle_id` "based upon the Registration and VIN" (v5.1); na v2 (2012) "based upon the VIN …
  records which lack a VIN in a correct format have a null Vehicle ID". Não há VIN, placa, nem identificador
  de estação; `postcode_area` é a área postal da estação, com `XX` para regiões com < 5 estações ativas (v2
  fixava a data de referência 30/09/2011; v5.1 não).
- **[DOC]** O guia **não afirma** se o `vehicle_id` é estável entre lançamentos anuais. **[EMP]** Entre os
  extratos de jan/2024 e jan/2025 (ambos publicados em 22/06/2026): 1.931.544 veículos de classe 4 em comum;
  entre 1.919.865 pares NT×NT, **100%** têm o mesmo `first_use_date` e a mesma `make`, e 99,66% têm odômetro
  não decrescente, evidência forte de persistência **dentro de um mesmo lote de publicação**.
- **[DOC]** DfT (2013) alerta que pareamentos falham por erro de digitação de VIN/placa e por *cherished transfers*
  (transferência de placa entre veículos), [INF] como o id atual combina placa e VIN, uma troca de placa pode
  gerar **novo `vehicle_id`** para o mesmo carro (quebra de trajetória).
- **[EMP]** Nenhum `vehicle_id` de classe 4 tem duas combinações marca/modelo distintas em jan/2024;
  `make`/`model` vêm do cadastro DVSA/DVLA, não são digitados pelo testador [DOC].
