# Regimes temporais: a mudança de 2018, a pandemia e as isenções

### Mudança de 20/05/2018 (Diretiva 2014/45/UE)

- **[DOC]** Introdução das categorias *Dangerous/Major/Minor* (user guide v5.1; blog DVSA "How the new MOT
  defect categories will work"; manual de inspeção, Introduction). Antes, o testador podia **marcar
  discricionariamente** um item como perigoso (`dangerous_mark`); depois, o conjunto de RfRs perigosos é
  pré-definido, "bringing consistency to what is recorded as dangerous".
- **[DOC]** Campo `rfr_deficiency_category` ausente nos datasets 2018–2021 (só a partir do dataset 2022, sem
  retroação).
- **[EMP]** A taxonomia de RfRs foi **inteiramente substituída** (ids 20000+ vs 501–5800): comparar taxas por
  componente entre antes e depois de 20/05/2018 exige uma tabela de correspondência entre as duas árvores. O campo
  `rfr_desc` de ambos os lados é a base para esse mapeamento [INF].
- **[DOC]** Também mudaram itens testados (novos itens, emissão de diesel mais rígida) e a isenção de 40 anos
  (seção abaixo) entrou na mesma data.


### Pandemia de COVID-19

- **[DOC]** gov.uk (news, 25/03/2020): "All cars, vans and motorcycles which usually would require an MOT
  test" receberam **isenção de 6 meses** a partir de **30/03/2020**, mantido o dever de conservação. Fim:
  veículos com MOT vencendo a partir de **01/08/2020** voltaram a precisar do teste (anúncio de 29/06/2020,
  Baroness Vere); quem venceu entre 30/03 e 31/07/2020 manteve os 6 meses.
- **[INF]** Consequências no dado: (i) queda abrupta de testes abr–jul/2020 e pico set/2020–jan/2021; (ii)
  intervalos entre testes consecutivos de ~18 meses para a coorte afetada (mais exposição por intervalo, taxas
  de falha por teste infladas); (iii) deslocamento permanente do "aniversário" do MOT para esses veículos.
  Tratar 2020–2021 como período especial (variável indicadora ou exclusão em análises de intervalo).


### Isenções e veículos históricos

- **[DOC]** Desde **20/05/2018**, isenção **rolante** para veículos "built or first registered more than 40
  years ago" sem "substantial changes" (gov.uk, historic vehicles exemption criteria). Antes disso, desde
  **18/11/2012**, eram isentos os fabricados antes de 01/01/1960 (Hansard, 21/05/2012). O teste voluntário
  continua possível [DOC para a regra pré-1960; INF para a atual].
- **[EMP]** 1.821 testes NT de classe 4 em jan/2024 são de veículos com > 40 anos, amostra voluntária, não
  representativa.
- **[DOC]** Outras isenções (user guide v5.1): veículos elétricos de carga, veículos de lagartas, trailers,
  etc.; e veículos usados de forma específica (ex.: indo para o teste) ou em certas ilhas.
