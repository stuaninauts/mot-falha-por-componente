# Falha de componentes de carros nos dados abertos de inspeção do Reino Unido (MOT)

Código do Trabalho de Conclusão de Curso em Ciência da Computação (INF/UFRGS, 2026). Usa o registro aberto da inspeção
veicular periódica do Reino Unido (MOT) para estudar a falha de cada componente do carro em três questões:

- **QP1:** qual técnica prevê melhor a falha na próxima inspeção;
- **QP2:** quanto a idade e a quilometragem informam sobre a falha de cada componente;
- **QP3:** se o excesso de falha de um modelo num componente se repete nos modelos de mesma plataforma.

## Dados

O dado não está no repositório. É o "Anonymised MOT tests and results", publicado pelo Department for Transport (DfT) e
pela Driver and Vehicle Standards Agency (DVSA) em <https://data.dft.gov.uk/anonymised-mot-test/>, e é baixado por
`scripts/download/motdl.py`. O dicionário dos campos usados está em [`docs/dado-mot/`](docs/dado-mot/).

O trabalho usou as inspeções de 2005 a 2025, baixadas entre 9 e 24 de setembro de 2026: um arquivo por ano de 2005 a 2023
(servidor do DfT) e um por mês de janeiro de 2024 a dezembro de 2025 (DVSA). O MOT é republicado ao longo do tempo, então um
download posterior pode trazer um dado um pouco diferente.

## Como rodar

Requisitos:

- Python 3.12 com [uv](https://docs.astral.sh/uv/) (`uv sync --extra boost`);
- `git` e `7z` (p7zip, para os arquivos anuais de 2017 a 2023);
- até 46 GB de RAM nas etapas maiores e espaço em disco para o dado bruto e os intermediários (dezenas de GB);
- GPU com CUDA 12, opcional: o XGBoost foi ajustado na GPU.

Rode a partir de um `git clone`, sem alterações em `scripts/` e `src/`: cada saída registra o commit do código que a gerou,
e os scripts param se o código não estiver commitado. Os comandos rodam da raiz do repositório, com `uv run python` (ou
`uv run --extra boost python` nas três questões). Cada script descreve no início o que lê, o que grava e suas opções
(`--help`). As saídas vão para `reports/` e `data/`.

```bash
# 1. download e ingestão (extrair item_detail.csv e item_group.csv de data/raw/mot/lookup.zip antes da ingestão)
python3 scripts/download/motdl.py
uv run python -m tcc.ingest --year 2005 --month all        # idem de 2005 a 2023
uv run python -m tcc.ingest --year 2024 --month 1          # idem para cada mês de 2024 e 2025

# 2. universo, recorte e componentes
uv run python scripts/balanceamento.py --amostra completo
uv run python scripts/recorte_e_particoes.py
uv run python scripts/crosswalk_2018.py volume             # depois: map, cover e continuity

# 3. modelos de carro
uv run python scripts/tabela_de_grafias.py
uv run python scripts/ranking_modelos.py

# 4. QP1 (cerca de 11 h); grava também o painel que a QP2 e a QP3 leem
uv run --extra boost python scripts/qp1_comparacao.py --fase completa --variaveis-r2 --interacao-idade-km \
  --grade-boosting --grade-margem 0.01 --grade-rodadas 2000 --otimizador-float64 --otimizador-tol 1e-4 \
  --otimizador-max-iter 500 --limite-variante-gib 40 --excluir-modelos dados_curados/vans/excluir_modelos.csv \
  --cache data/processed/qp1 --aviso-que-some variavel --alvos todos \
  --modelos data/processed/qp1/modelos --saida reports/qp1
uv run --extra boost python scripts/qp1_discriminacao.py --rodada qp1 --alvos global

# 5. QP2
uv run --extra boost python scripts/qp2_tempo_ou_uso.py --alvos todos
uv run --extra boost python scripts/qp2_tempo_ou_uso.py --alvos todos --robustez a   # idem com --robustez b
uv run --extra boost python scripts/qp2_tempo_ou_uso.py --consolidar-robustez

# 6. QP3
uv run python scripts/qp3_geracoes.py
uv run python scripts/qp3_unificar_geracoes.py
uv run --extra boost python scripts/qp3_peca_ou_carro.py \
  --geracoes reports/qp3/geracoes_unificada --saida reports/qp3/peca_ou_carro_unificada
uv run --extra boost python scripts/qp3_permutacao.py --leitura principal=reports/qp3/peca_ou_carro_unificada \
  --saida reports/qp3/unificacao/permutacao.json
```

## Tabelas fixas (`dados_curados/`)

- `vans/excluir_modelos.csv`: modelos de van e derivados retirados do universo;
- `plataformas/mapa_plataformas.csv`: modelo e plataforma, a partir da Wikipédia e da DBpedia;
- `plataformas/geracoes.csv`: gerações de cada modelo, com anos e plataforma;
- `plataformas/unificacao_nomes.csv`: nomes diferentes da mesma plataforma.

A regra que leva os códigos de defeito anteriores a 2018 à árvore atual está em `src/tcc/crosswalk_2018_curado.csv`.

## Licença e atribuição

Código sob a licença MIT ([`LICENSE`](LICENSE)).

Contains public sector information licensed under the Open Government Licence v3.0
(<https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/>). Além do dado baixado pelos scripts, o
dicionário em `docs/dado-mot/` e a tabela `src/tcc/crosswalk_2018_curado.csv` reproduzem nomes e descrições publicados
pela DVSA.

As tabelas de `dados_curados/plataformas/` foram montadas a partir da Wikipédia (texto sob CC BY-SA 4.0) e da DBpedia
(CC BY-SA 3.0); `geracoes.csv` traz, em `urls`, a página que sustenta cada linha.
