"""Painel de intervalos: uma linha por par de episódios de inspeção consecutivos do mesmo veículo.

É a base dos modelos da QP1 ("chance de este carro falhar na próxima inspeção"): o
intervalo começa num episódio de inspeção (tudo o que se sabe ali é preditor) e termina no
seguinte (o resultado inicial dele é o alvo). O painel parte do universo do balanceamento, sem
refazê-lo: `tcc.balanceamento.sql_inspecoes`.

Episódio: um NT que não é reteste, mais os NT feitos
até JANELA_RETESTE dias depois dele enquanto o episódio segue reprovado (o NT anterior do episódio
é F). O prazo conta do NT que abre o episódio, como o do RT. O NT de reteste não abre
intervalo nem é alvo: fica em n_retestes_nt / reteste_nt_passou / test_id_ultimo_reteste. Só F
abre a janela: PRS já é reparo confirmado e P não tem o que retestar, então NT curto
depois de P ou PRS é intervalo normal. NT de 15 a 30 dias depois de episódio que terminou em F é
intervalo normal, com a flag pos_falha_15_30d.

Regras aplicadas:
  - universo e um NT por veículo-dia: herdados de sql_inspecoes
  - reprovou = F ou PRS, herdado; RT não entra (não está no universo); episódio acima
  - km: parte fechada: km nulo ou zero = ausência; 99999/999999 descartados (viram nulo);
    9999/11111/111111/123456 sinalizados; mi/dia só com intervalo >= 30 dias; 274 mi/dia
    sinalizado; intervalo longo não é descartado (dias fica como coluna); milhas assumidas
    só em 2022+, então intervalo que começa antes de 2022 leva unidade_nao_verificada
  - idade no NT que abre o episódio, fracionária, e regime_anual, herdados
  - atributos reconciliados e atributo_divergente herdados: sinalizar, não descartar
  - na QP1 (`atributos="momento"`), make, model, fuel_type e as marcas de cadastro são
    os da própria inspeção, não os da publicação mais recente; sem datas como variável;
    histórico em janela fixa dos 2 episódios anteriores
  - nomes do fato_intervalo (_ini/_fim, dias, delta_mi, mi_dia); as pontas são os
    test_id dos NT que abrem os episódios; sem regime_fim (só taxonomia_* e regime_anual_ini)
  - QP1 = toda falha: reprovou_fim conta toda reprovação, com ou sem falha prévia
  - marca que começa com "DVSA" → nao_e_veiculo; UNCLASSIFIED/UNKNOWN →
    cadastro_desconhecido. Pelo cadastro reconciliado, que é um por id: a marca
    vale para todos os intervalos do id. Nada é descartado.
  - dias é pós-evento na QP1; o intervalo longo da COVID fica com marca de período
  - estado por componente nas pontas (`sql_componentes`): quem cruza 2018 e como (ver abaixo)

Em aberto e NÃO aplicado aqui (o painel só sinaliza, quem modela filtra):
  - delta negativo e limiares 274/500/720: só flags
  - data_futura herdada como marcador provisório
  - entrada tardia: seq e n_falhas_previas contam só o que está dentro do recorte lido; por isso
    saíram das variáveis da QP1, que usa só os 2 episódios anteriores
  - subsistemas que não cruzam 2018: começam em 20/05/2018; ver `sql_componentes`

Momento da previsão da QP1: o FECHAMENTO do episódio de início (o carro sai aprovado ou o dono
desiste), até JANELA_RETESTE dias depois do NT que o abre, não o próprio NT. É o que torna
n_retestes_nt e reteste_nt_passou preditores: sabidos ao fechar, antes da inspeção periódica seguinte.

Vazamento (QP1): tudo o que só se conhece no fim do intervalo fica
fora de `preditores_a()`, em dois papéis de ESQUEMA. "pos_evento" são os valores do fim (o km da
inspeção seguinte é o caso nomeado; também dias, delta_mi e mi_dia do próprio intervalo). "flag_fim"
são as marcas e chaves calculadas com o fim ou com dias (ex.: mi_dia_valido, pos_falha_15_30d,
km_ausente_fim, taxonomia_fim): filtrar o treino da QP1 por elas é condicionar no desfecho.
Atributos do veículo: com `atributos="momento"` (o modo da QP1), make, model,
fuel_type, nao_e_veiculo e cadastro_desconhecido são os registrados na inspeção que abre o episódio; a
reconciliação pela publicação mais recente vazava sobrevivência (quem fica com a grafia antiga é
quem saiu da frota). A grafia é unificada depois, pela tabela fixa de `tcc.grafias`. Com
`atributos="reconciliados"` (padrão, o das saídas descritivas) eles vêm da
trajetória inteira do id. A data de primeiro uso (e daí a idade, data_futura e os filtros de idade) segue o
universo que entra: `sql_inspecoes(..., primeiro_uso="momento")` na QP1.
atributo_divergente continua sendo da trajetória inteira (só sinaliza; não é variável nem filtro da QP1).
"""
from __future__ import annotations

# O mesmo prazo do RT.
JANELA_RETESTE = 14
FAIXA_POS_FALHA = (15, 30)

# Regra de km, parte fechada.
SENTINELAS_DESCARTE = (99999, 999999)
SENTINELAS_CANDIDATAS = (9999, 11111, 111111, 123456)
LIMIAR_MI_DIA = 274  # 100.000 mi/ano (DfT 2013), regra base; a sensibilidade fica para a análise
DIAS_MINIMOS_USO = 30

# A árvore de defeitos troca em 20/05/2018.
INICIO_TAXONOMIA_DIRETIVA = "2018-05-20"

# Regra de km: "assumir milhas em 2022+; leituras anteriores precisam de detector de km" (sem detector ainda).
INICIO_MILHAS_ASSUMIDAS = "2022-01-01"

# Prefixos da marca (maiúsculas), os mesmos do diagnóstico.
PREFIXO_NAO_E_VEICULO = ("DVSA",)
PREFIXOS_CADASTRO_DESCONHECIDO = ("UNCLASSIFIED", "UNKNOWN")

# Papel de cada coluna. "preditor_a": conhecido no momento da previsão da QP1, o fechamento do episódio
# de início (até JANELA_RETESTE dias depois do NT que o abre); "alvo": o que a QP1 prediz;
# "pos_evento": valor que só se conhece no fim, não pode ser preditor da QP1 (serve à QP2);
# "flag_fim": marca ou chave calculada com o fim do intervalo ou com dias; não é preditor da QP1, e
#   filtrar o treino da QP1 por ela é condicionar no desfecho (serve à QP2, ou a descrever);
# "flag": marcador de qualidade conhecido no início, para filtrar ou estratificar; "chave": identificação;
# "fora_da_a": conhecido no início, mas fora das variáveis da QP1 por decisão (datas e histórico desde o início da base):
#   calendário disfarçado ou dependente do truncamento à esquerda.
ESQUEMA: dict[str, tuple[str, str]] = {
    "vehicle_id": ("chave", ""),
    "seq": ("fora_da_a", "ordem do episódio no veículo, dentro do recorte; fora da QP1"),
    "test_id_ini": ("chave", "NT que abre o episódio de início; liga a fato_item"),
    "test_id_fim": ("chave", "NT que abre o episódio seguinte; chave do desfecho, liga aos itens do alvo"),
    "test_id_ultimo_reteste": ("chave", "último NT de reteste do episódio de início"),
    "test_date_ini": ("fora_da_a", "data não é variável da QP1"),
    "test_date_fim": ("pos_evento", ""),
    "pub_year_ini": ("chave", "publicação de origem (partição year)"),
    "pub_year_fim": ("flag_fim", "publicação de origem (partição year)"),
    "make": ("preditor_a", "na QP1, o da inspeção; reconciliado no modo padrão"),
    "model": ("preditor_a", "na QP1, o da inspeção; reconciliado no modo padrão; a normalização é tratada à parte"),
    "fuel_type": ("preditor_a", "na QP1, o da inspeção; reconciliado no modo padrão"),
    "first_use_date": ("fora_da_a", "na QP1, a da inspeção; não é variável"),
    "idade_ini": ("preditor_a", ""),
    "idade_fim": ("pos_evento", ""),
    "test_result_ini": ("preditor_a", "resultado inicial do episódio"),
    "reprovou_ini": ("preditor_a", "F ou PRS, resultado inicial"),
    "n_retestes_nt": ("preditor_a", "NT de reteste no episódio; sabido no fechamento (<= 14 dias)"),
    "reteste_nt_passou": ("preditor_a", "último reteste P ou PRS; nulo sem reteste NT"),
    "n_falhas_previas": ("fora_da_a", "episódios reprovados antes do início, dentro do recorte; "
                                      "fora da QP1"),
    "n_reprovados_2_anteriores": ("preditor_a", "episódios reprovados (F ou PRS no NT que abre) entre "
                                               "os 2 anteriores ao de início (t−1, t−2), carro inteiro"),
    "n_episodios_2_anteriores": ("preditor_a", "quantos desses 2 episódios existem no recorte (0–2)"),
    "test_mileage_ini": ("preditor_a", "limpo"),
    "mi_dia_anterior": ("preditor_a", "uso do intervalo anterior, conhecido no início"),
    "mi_dia_anterior_valido": ("flag", ""),
    "test_result_fim": ("alvo", "resultado inicial do episódio seguinte"),
    "reprovou_fim": ("alvo", "toda falha"),
    "test_mileage_fim": ("pos_evento", "limpo; km da inspeção seguinte (QP1)"),
    "dias": ("pos_evento", "pós-evento na QP1 por decisão do projeto"),
    "delta_mi": ("pos_evento", ""),
    "mi_dia": ("pos_evento", "nulo se dias < 30"),
    "taxonomia_ini": ("chave", "legada ou diretiva"),
    "taxonomia_fim": ("flag_fim", "legada ou diretiva"),
    "km_ausente_ini": ("flag", "nulo, zero ou sentinela descartada"),
    "km_ausente_fim": ("flag_fim", ""),
    "km_sentinela_candidata_ini": ("flag", ""),
    "km_sentinela_candidata_fim": ("flag_fim", ""),
    "delta_negativo": ("flag_fim", "regra em aberto"),
    "mi_dia_acima_limiar": ("flag_fim", "> 274 mi/dia"),
    "mi_dia_valido": ("flag_fim", "ambos km, dias >= 30, delta >= 0, <= 274; não cobre a unidade"),
    "unidade_nao_verificada": ("flag", "começa antes de 2022, sem detector de km"),
    "pos_falha_15_30d": ("flag_fim", "episódio de início terminou em F e dias entre 15 e 30"),
    "regime_anual_ini": ("flag", "idade < 2,5 anos"),
    "atributo_divergente": ("flag", "sinalizar, não descartar"),
    "data_futura": ("flag", "marcador provisório do balanceamento"),
    "nao_e_veiculo": ("flag", "marca começa com DVSA; na QP1, a marca da inspeção"),
    "cadastro_desconhecido": ("flag", "marca começa com UNCLASSIFIED ou UNKNOWN; na QP1, a da inspeção"),
}


def preditores_a() -> list[str]:
    """Colunas que um modelo da QP1 pode usar como entrada (conhecidas no fechamento do episódio)."""
    return [c for c, (papel, _) in ESQUEMA.items() if papel == "preditor_a"]


# ------------------------------------------------------------------------------------------------------------------
# Variáveis da configuração final: fora da lista congelada da configuração base e da configuração preliminar
# ------------------------------------------------------------------------------------------------------------------
# Papel próprio, "preditor_a_r2": `preditores_a()` não as vê. Só saem do painel com `sql_painel(..., r2=True)`; sem
# a opção, a saída é a de sempre (o cache da configuração base e da configuração preliminar não muda). Histórico só na janela fixa dos 2
# episódios anteriores (t−1, t−2), como n_reprovados_2_anteriores, e calculado na mesma janela `v`
# de `sql_painel`, ANTES do filtro de top-500 e de idade: depois do filtro, o "anterior" de um carro cujo episódio
# t−1 saiu (outro make × model naquele ano, sem idade) viraria t−2 sem aviso.
DIAS_ANO = 365.25
# Idade mínima para o uso médio de vida (km ÷ idade): abaixo dela o denominador perto de zero faz a razão explodir.
# Escolha própria: o 1º MOT no Reino Unido é aos 3 anos, então idade < 1 no início é caso de cadastro, não de uso.
IDADE_MIN_USO_DE_VIDA = 1.0

ESQUEMA_R2: dict[str, tuple[str, str]] = {
    "test_id_anterior": ("chave", "NT que abre o episódio t−1 (lag na janela v); liga aos itens do aviso anterior"),
    "reprovou_anterior": ("preditor_a_r2", "o episódio t−1 reprovou (F ou PRS no NT que abre); nulo sem t−1"),
    "anos_desde_inspecao_anterior": ("preditor_a_r2", "duração do intervalo t−1 → t, já encerrado no início; nulo sem "
                                                      "t−1"),
    "mi_por_ano_de_vida": ("preditor_a_r2", "uso médio de vida = km limpo ÷ idade no início (Dziedziak et al. "
                                            f"2021, só o resumo lido); nulo se idade < {IDADE_MIN_USO_DE_VIDA}; "
                                            "inválido e winsorização em tcc.candidatos (KM_INVALIDO_R2)"),
}

# Saíram em revisão, com o motivo; ficam aqui para o teste conferir que não voltam.
RETIRADAS_R2: dict[str, str] = {
    "anos_desde_ultima_reprovacao": "olhava a base inteira para trás (depende do início da base); na janela "
                                    "t−1, t−2 a categoria (t−1 / só t−2 / nenhuma) é função de reprovou_anterior e "
                                    "n_reprovados_2_anteriores, então seria redundante",
    "fracao_falhas_previas": "n_falhas_previas ÷ (seq − 1): as duas são fora_da_a",
}


def _sql_colunas_r2(janela: str = "v") -> str:
    """As expressões da configuração final no CTE `p` de `sql_painel` (colunas de `a`, janela `janela` do veículo)."""
    return (f"lag(test_id) OVER {janela} AS test_id_anterior, lag(reprovou) OVER {janela} AS reprovou_anterior, "
            f"date_diff('day', lag(test_date) OVER {janela}, test_date) / {DIAS_ANO} AS anos_desde_inspecao_anterior, "
            f"CASE WHEN idade >= {IDADE_MIN_USO_DE_VIDA} THEN km / idade END AS mi_por_ano_de_vida,")


def colunas_pos_evento() -> list[str]:
    """Tudo o que depende do fim do intervalo: valores (pos_evento) e marcas ou chaves (flag_fim)."""
    return [c for c, (papel, _) in ESQUEMA.items() if papel in ("pos_evento", "flag_fim")]


def _prefixo(col: str, prefixos: tuple[str, ...]) -> str:
    return "(" + " OR ".join(f"upper({col}) LIKE '{p}%'" for p in prefixos) + ")"


ATRIBUTOS = ("reconciliados", "momento")


def sql_painel(inspecoes: str, janela_reteste: int | None = JANELA_RETESTE, atributos: str = "reconciliados",
               r2: bool = False) -> str:
    """Intervalos entre episódios de inspeção consecutivos do mesmo veículo.

    `inspecoes` é o resultado de `sql_inspecoes` (tabela ou subconsulta entre parênteses). O último
    episódio de cada veículo no recorte não gera linha: não há inspeção seguinte observada. Veículo
    sem vehicle_id não forma intervalo. `janela_reteste=None` desliga o episódio (todo NT abre
    intervalo): serve só para comparar com o painel sem a regra de reteste.

    `atributos="momento"` (QP1): make, model, fuel_type e as marcas de cadastro
    vêm de `*_momento` (a própria inspeção que abre o episódio); `"reconciliados"` (padrão): da publicação mais
    recente, como nas saídas descritivas.

    `r2=True` acrescenta as colunas de ESQUEMA_R2 (configuração final), calculadas na janela `v`, com todos os episódios
    do veículo no recorte, antes de qualquer filtro de quem chama. Sem a opção, a saída é exatamente ESQUEMA.
    """
    if atributos not in ATRIBUTOS:
        raise ValueError(f"atributos deve ser um de {ATRIBUTOS}: {atributos!r}")
    sufixo = "_momento" if atributos == "momento" else ""
    mk = f"make{sufixo}"
    desc = ", ".join(str(x) for x in SENTINELAS_DESCARTE)
    cand = ", ".join(str(x) for x in SENTINELAS_CANDIDATAS)
    jan = -1 if janela_reteste is None else int(janela_reteste)
    lo, hi = FAIXA_POS_FALHA
    return f"""
    WITH RECURSIVE n AS (  -- o episódio se decide numa projeção estreita; o resto só entra no fim
        SELECT vehicle_id, test_id, test_date, test_result,
               -- candidato a reteste: o NT anterior é F e está a até `jan` dias
               coalesce(lag(test_result) OVER o = 'F'
                        AND date_diff('day', lag(test_date) OVER o, test_date) <= {jan}, false) AS cont
        FROM {inspecoes}
        WHERE vehicle_id IS NOT NULL
        WINDOW o AS (PARTITION BY vehicle_id ORDER BY test_date, test_id)
    ), ilha AS (  -- cadeia de candidatos pendurada num NT que não é candidato
        SELECT *, sum((NOT cont)::INT) OVER (PARTITION BY vehicle_id ORDER BY test_date, test_id) AS g
        FROM n
    ), ilha2 AS (
        SELECT *,
               row_number() OVER (PARTITION BY vehicle_id, g ORDER BY test_date, test_id) - 1 AS k,
               {jan} >= 0 AND max(date_diff('day', min_date, test_date)) OVER (PARTITION BY vehicle_id, g) > {jan}
                   AS estoura
        FROM (SELECT *, min(test_date) OVER (PARTITION BY vehicle_id, g) AS min_date FROM ilha)
    ), ov AS (  -- só as cadeias que passam do prazo contado do NT que abre: percorridas uma a uma
        SELECT vehicle_id, g, k, test_date FROM ilha2 WHERE estoura
    ), walk AS (
        SELECT vehicle_id, g, k, test_date AS ancora, false AS reteste FROM ov WHERE k = 0
        UNION ALL
        SELECT o.vehicle_id, o.g, o.k,
               CASE WHEN date_diff('day', w.ancora, o.test_date) <= {jan} THEN w.ancora ELSE o.test_date END,
               date_diff('day', w.ancora, o.test_date) <= {jan}
        FROM walk w JOIN ov o ON o.vehicle_id = w.vehicle_id AND o.g = w.g AND o.k = w.k + 1
    ), rt AS (
        SELECT i.vehicle_id, i.test_id, i.test_date, i.test_result,
               CASE WHEN i.estoura THEN w.reteste ELSE i.cont END AS reteste_nt
        FROM ilha2 i LEFT JOIN walk w ON i.estoura AND w.vehicle_id = i.vehicle_id AND w.g = i.g AND w.k = i.k
    ), rt2 AS (
        SELECT *, sum((NOT reteste_nt)::INT) OVER (PARTITION BY vehicle_id ORDER BY test_date, test_id) AS ep
        FROM rt
    ), ab AS (  -- uma linha por episódio: o NT que o abre e o resumo dos seus retestes
        SELECT arg_min(test_id, test_date) AS test_id_abre,
               count(*) - 1 AS n_retestes_nt,
               arg_max(test_result, test_date) AS ultimo_resultado,
               arg_max(test_id, test_date) FILTER (WHERE reteste_nt) AS test_id_ultimo_reteste
        FROM rt2 GROUP BY vehicle_id, ep
    ), a AS (
        SELECT x.*, ab.n_retestes_nt, ab.ultimo_resultado, ab.test_id_ultimo_reteste,
               x.test_mileage IS NULL OR x.test_mileage <= 0 OR x.test_mileage IN ({desc}) AS km_ausente,
               coalesce(x.test_mileage IN ({cand}), false) AS km_sentinela_candidata,
               CASE WHEN x.test_mileage > 0 AND x.test_mileage NOT IN ({desc}) THEN x.test_mileage END AS km,
               CASE WHEN x.test_date >= DATE '{INICIO_TAXONOMIA_DIRETIVA}' THEN 'diretiva' ELSE 'legada' END
                   AS taxonomia
        FROM {inspecoes} x JOIN ab ON x.test_id = ab.test_id_abre
        WHERE x.vehicle_id IS NOT NULL
    ), p AS (
        SELECT vehicle_id,
               row_number() OVER v AS seq,
               test_id AS test_id_ini,           lead(test_id) OVER v AS test_id_fim,
               test_id_ultimo_reteste,
               test_date AS test_date_ini,       lead(test_date) OVER v AS test_date_fim,
               year AS pub_year_ini,             lead(year) OVER v AS pub_year_fim,
               make{sufixo} AS make, model{sufixo} AS model, fuel_type{sufixo} AS fuel_type, first_use_date,
               idade AS idade_ini,               lead(idade) OVER v AS idade_fim,
               test_result AS test_result_ini,   lead(test_result) OVER v AS test_result_fim,
               reprovou AS reprovou_ini,         lead(reprovou) OVER v AS reprovou_fim,
               n_retestes_nt,
               CASE WHEN n_retestes_nt > 0 THEN ultimo_resultado IN ('P', 'PRS') END AS reteste_nt_passou,
               ultimo_resultado = 'F' AS episodio_terminou_em_f,
               coalesce(sum(reprovou::INT) OVER (PARTITION BY vehicle_id ORDER BY test_date, test_id
                        ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0) AS n_falhas_previas,
               -- janela fixa dos 2 episódios anteriores ao de início (t−1, t−2), carro inteiro
               coalesce(sum(reprovou::INT) OVER (PARTITION BY vehicle_id ORDER BY test_date, test_id
                        ROWS BETWEEN 2 PRECEDING AND 1 PRECEDING), 0) AS n_reprovados_2_anteriores,
               count(*) OVER (PARTITION BY vehicle_id ORDER BY test_date, test_id
                        ROWS BETWEEN 2 PRECEDING AND 1 PRECEDING) AS n_episodios_2_anteriores,
               {_sql_colunas_r2("v") if r2 else ""}
               km AS test_mileage_ini,           lead(km) OVER v AS test_mileage_fim,
               taxonomia AS taxonomia_ini,       lead(taxonomia) OVER v AS taxonomia_fim,
               km_ausente AS km_ausente_ini,     lead(km_ausente) OVER v AS km_ausente_fim,
               km_sentinela_candidata AS km_sentinela_candidata_ini,
               lead(km_sentinela_candidata) OVER v AS km_sentinela_candidata_fim,
               regime_anual AS regime_anual_ini,
               atributo_divergente, data_futura,
               coalesce({_prefixo(mk, PREFIXO_NAO_E_VEICULO)}, false) AS nao_e_veiculo,
               coalesce({_prefixo(mk, PREFIXOS_CADASTRO_DESCONHECIDO)}, false) AS cadastro_desconhecido
        FROM a
        WINDOW v AS (PARTITION BY vehicle_id ORDER BY test_date, test_id)
    ), i AS (
        SELECT *,
               date_diff('day', test_date_ini, test_date_fim) AS dias,
               test_mileage_fim - test_mileage_ini AS delta_mi
        FROM p
        WHERE test_id_fim IS NOT NULL
    ), m AS (
        SELECT *,
               CASE WHEN dias >= {DIAS_MINIMOS_USO} THEN delta_mi / dias END AS mi_dia,
               coalesce(delta_mi < 0, false) AS delta_negativo,
               episodio_terminou_em_f AND dias BETWEEN {lo} AND {hi} AS pos_falha_15_30d
        FROM i
    ), q AS (
        SELECT *,
               coalesce(mi_dia > {LIMIAR_MI_DIA}, false) AS mi_dia_acima_limiar,
               coalesce(mi_dia >= 0 AND mi_dia <= {LIMIAR_MI_DIA}, false) AS mi_dia_valido,
               test_date_ini < DATE '{INICIO_MILHAS_ASSUMIDAS}' AS unidade_nao_verificada
        FROM m
    )
    SELECT {", ".join(list(ESQUEMA) + (list(ESQUEMA_R2) if r2 else []))}
    FROM (SELECT *,
                 lag(mi_dia) OVER w AS mi_dia_anterior,
                 lag(mi_dia_valido) OVER w AS mi_dia_anterior_valido
          FROM q WINDOW w AS (PARTITION BY vehicle_id ORDER BY seq))
    """




# ------------------------------------------------------------------------------------------------------------------
# Estado por componente nas pontas do intervalo
# ------------------------------------------------------------------------------------------------------------------
# Unidade: o subsistema da Diretiva (nível 2 da árvore), rotulado "s<id>", ou o grupo fundido da verificação de continuidade,
# rotulado "g<i>" (os mesmos rótulos de tcc.continuidade). Antes de 20/05/2018 só existem os
# subsistemas contínuos sozinhos e os grupos que contêm um contínuo só fundido, com todos os membros que o mapeamento
# congelado lhes dá. A partir de 20/05/2018 existe todo subsistema da Diretiva (os que não cruzam começam aí;
# questão em aberto) e continuam os grupos que cruzam, para a série do grupo não quebrar.
#
# Tipos (pelo rfr_type_code, nunca pela categoria):
#   falhou = item F ou P  (PRS conta como falha; toda falha na QP1)
#   aviso  = item A  (por decisão do projeto): só o A, para que a série de aviso seja a mesma nas duas árvores:
#            o M só existe na Diretiva, e juntá-lo ao aviso faria a série saltar em 20/05/2018. O A e o M são estados distintos.
#   menor  = item M, à parte; falso, e não nulo, antes de 2018, quando o M não existia
TIPOS_FALHA = ("F", "P")
TIPOS_AVISO = ("A",)
TIPO_MENOR = "M"
PONTAS = ("ini", "reteste", "fim")
ESTADOS = ("falhou", "aviso", "menor")

# Papel de cada coluna da tabela longa, com o mesmo vocabulário de ESQUEMA. A ponta "reteste" é o último NT de reteste
# do episódio de início: sabido no fechamento do episódio, logo preditor da QP1, como n_retestes_nt.
ESQUEMA_COMPONENTES: dict[str, tuple[str, str]] = {
    "vehicle_id": ("chave", ""),
    "test_id_ini": ("chave", "liga ao painel: um intervalo por test_id_ini"),
    "unidade": ("chave", "s<subsistema> ou g<grupo fundido da verificação de continuidade>"),
    "falhou_ini": ("preditor_a", "item F ou P da unidade no NT que abre o episódio de início"),
    "aviso_ini": ("preditor_a", "item A no NT que abre o episódio de início"),
    "menor_ini": ("preditor_a", "item M (só Diretiva) no NT que abre o episódio de início"),
    "falhou_reteste": ("preditor_a", "item F ou P no último NT de reteste; nulo sem reteste NT"),
    "aviso_reteste": ("preditor_a", "item A no último NT de reteste; nulo sem reteste NT"),
    "menor_reteste": ("preditor_a", "item M no último NT de reteste; nulo sem reteste NT"),
    "falhou_fim": ("alvo", "item F ou P da unidade no NT que abre o episódio seguinte"),
    "aviso_fim": ("pos_evento", "item A no episódio seguinte; só se conhece no fim"),
    "menor_fim": ("pos_evento", "item M no episódio seguinte; só se conhece no fim"),
}

SEPARADOR_LARGO = "__"  # coluna larga = <coluna da longa>__<unidade>, ex.: falhou_fim__s20233


def papel_componente(coluna: str) -> str:
    """Papel de uma coluna da tabela longa ou da larga (o sufixo __<unidade> não muda o papel)."""
    return ESQUEMA_COMPONENTES[coluna.split(SEPARADOR_LARGO)[0]][0]


def cruzam_2018(linhas_sub: list[dict], linhas_grupo: list[dict],
                grupos: list[frozenset[int]]) -> tuple[set[int], set[int]]:
    """(subsistemas que cruzam sozinhos, índices dos grupos que cruzam), lidos das saídas da verificação de continuidade.

    `linhas_sub` = linhas de reports/continuidade_2018/continuidade_por_subsistema.csv; `linhas_grupo` = de
    grupos_fundidos.csv; `grupos` = tcc.continuidade.grupos_fundidos da tabela congelada. Cruza sozinho quem tem
    veredito "continuo"; cruza como grupo o grupo de quem tem "continuo_so_fundido". Confere que os membros gravados
    no CSV são os do mapeamento congelado: se não forem, a verificação de continuidade rodou sobre outra tabela e a regra não vale.
    """
    from tcc import continuidade as ct
    rotulo = {ct.unidade_grupo(i): i for i in range(len(grupos))}
    for g in linhas_grupo:
        i = rotulo.get(g["unidade"])
        membros = {int(x) for x in g["membros_id"].split(";") if x.strip()}
        if i is None or grupos[i] != membros:
            raise ValueError(f"grupo {g['unidade']} do CSV ({sorted(membros)}) não é o do mapeamento congelado")
    sozinhos = {int(r["subsystem_id"]) for r in linhas_sub if r["veredito"] == ct.CONTINUO}
    fundidos = [r for r in linhas_sub if r["veredito"] == ct.CONTINUO_FUNDIDO]
    idx = set()
    for r in fundidos:
        if r["grupo"] not in rotulo or int(r["subsystem_id"]) not in grupos[rotulo[r["grupo"]]]:
            raise ValueError(f"subsistema {r['subsystem_id']} contínuo só fundido sem grupo coerente ({r['grupo']!r})")
        idx.add(rotulo[r["grupo"]])
    return sozinhos, idx


def unidades_componentes(sub: dict[int, int], classe: dict[int, str], grupos: list[frozenset[int]],
                         sozinhos: set[int], grupos_que_cruzam: set[int]) -> tuple[list[tuple[int, str]], dict[str, bool]]:
    """(pares rfr_id → unidade, unidade → cruza 2018), pela regra de cruzamento de 2018.

    `sub`/`classe` = tcc.continuidade.mapeamento_congelado (o mesmo da verificação de continuidade). Item da Diretiva (classe "ue") vai ao
    seu subsistema e ao grupo que cruza, se o subsistema é membro. Item legado vai ao subsistema só se ele cruza
    sozinho, e ao grupo que cruza que contém o seu subsistema primário (inclusive membro abaixo do piso ou novo). Os
    demais (legado de subsistema que não cruza, sem alvo ou sem regra, grupo 10000 e "not tested") não vão a nada:
    a mesma definição de unidade em que a continuidade foi verificada. Um rfr pode ir a duas unidades.
    """
    from tcc import continuidade as ct
    grupo_de = {s: i for i in grupos_que_cruzam for s in grupos[i]}
    pares: list[tuple[int, str]] = []
    unidades: dict[str, bool] = {ct.unidade_grupo(i): True for i in sorted(grupos_que_cruzam)}
    for rfr, s in sorted(sub.items()):
        c = classe.get(rfr)
        if c not in ("ue", "legado"):
            continue
        if c == "ue":
            unidades[ct.unidade_sub(s)] = s in sozinhos
        if c == "ue" or s in sozinhos:
            pares.append((rfr, ct.unidade_sub(s)))
        if s in grupo_de:
            pares.append((rfr, ct.unidade_grupo(grupo_de[s])))
    return pares, unidades


def _definida(cruza: str, taxonomia: str) -> str:
    """A unidade existe na inspeção: cruza 2018 ou a inspeção é da árvore da Diretiva."""
    return f"({cruza} OR {taxonomia} = 'diretiva')"


def sql_componentes(painel: str, itens: str, rfr_unidade: str, unidades: str) -> str:
    """Estado por unidade nas pontas de cada intervalo, em forma longa e esparsa.

    `painel` = saída de `sql_painel` (usa vehicle_id, test_id_ini, test_id_fim, test_id_ultimo_reteste,
    taxonomia_ini, taxonomia_fim); `itens` = (test_id, rfr_id, rfr_type_code), qualquer recorte que contenha as
    pontas; `rfr_unidade` = (rfr_id, unidade) e `unidades` = (unidade, cruza_2018), de `unidades_componentes`.

    Uma linha por (intervalo, unidade) com algum item da unidade em alguma ponta. Linha ausente = falso **só onde a
    unidade existe** na ponta (cruza_2018, ou taxonomia_* = 'diretiva'); onde não existe, é inexistente, e uma taxa
    sobre o painel inteiro tem de filtrar o denominador por essa condição (`sql_componentes_largo` já o faz).
    Colunas em ESQUEMA_COMPONENTES. Valor nulo = a unidade não existe naquela ponta: subsistema que não cruza, numa
    inspeção anterior a 20/05/2018. A era de cada ponta é a `taxonomia_*` do painel, pela data; a
    ponta "reteste" usa a era do NT que abre o episódio (reteste e NT inicial são a mesma inspeção),
    então se comparam na mesma unidade (**escolha própria**; só muda algo num episódio aberto até 19/05/2018 com
    reteste a partir de 20/05/2018). Ela é nula também quando o episódio não teve reteste NT.
    """
    falha = ", ".join(f"'{t}'" for t in TIPOS_FALHA)
    aviso = ", ".join(f"'{t}'" for t in TIPOS_AVISO)
    liga = " UNION ALL ".join(
        f"SELECT p.vehicle_id, p.test_id_ini, e.unidade, '{ponta}' AS ponta, e.falhou, e.aviso, e.menor "
        f"FROM {painel} p JOIN estado e ON e.test_id = p.{col}"
        for ponta, col in (("ini", "test_id_ini"), ("reteste", "test_id_ultimo_reteste"), ("fim", "test_id_fim")))
    agrega = ",\n               ".join(f"bool_or({e}) FILTER (WHERE ponta = '{p}') AS {e}_{p}"
                                      for p in PONTAS for e in ESTADOS)
    def_ini = _definida("u.cruza_2018", "p.taxonomia_ini")
    def_fim = _definida("u.cruza_2018", "p.taxonomia_fim")
    cond = {"ini": def_ini, "reteste": f"({def_ini} AND p.test_id_ultimo_reteste IS NOT NULL)", "fim": def_fim}
    saida = ",\n           ".join(f"CASE WHEN {cond[p]} THEN coalesce(a.{e}_{p}, false) END AS {e}_{p}"
                                  for p in PONTAS for e in ESTADOS)
    algum = " OR ".join(f"coalesce({e}_{p}, false)" for p in PONTAS for e in ESTADOS)
    cols = ", ".join(ESQUEMA_COMPONENTES)
    return f"""
    WITH pontas AS (
        SELECT test_id_ini AS test_id FROM {painel}
        UNION SELECT test_id_fim FROM {painel}
        UNION SELECT test_id_ultimo_reteste FROM {painel} WHERE test_id_ultimo_reteste IS NOT NULL
    ), estado AS (  -- por inspeção e unidade: 1 menção basta
        SELECT i.test_id, m.unidade,
               bool_or(i.rfr_type_code IN ({falha})) AS falhou,
               bool_or(i.rfr_type_code IN ({aviso})) AS aviso,
               bool_or(i.rfr_type_code = '{TIPO_MENOR}') AS menor
        FROM {itens} i
        JOIN {rfr_unidade} m USING (rfr_id)
        SEMI JOIN pontas USING (test_id)
        GROUP BY ALL
    ), liga AS ({liga}
    ), a AS (
        SELECT vehicle_id, test_id_ini, unidade,
               {agrega}
        FROM liga GROUP BY ALL
    ), d AS (
        SELECT a.vehicle_id, a.test_id_ini, a.unidade,
           {saida}
        FROM a
        JOIN {painel} p USING (test_id_ini)
        JOIN {unidades} u USING (unidade)
    )
    SELECT {cols} FROM d WHERE {algum}
    """


def sql_componentes_largo(painel: str, longo: str, unidades: dict[str, bool],
                          colunas: tuple[str, ...] = ("falhou_ini", "aviso_ini", "falhou_reteste", "falhou_fim",
                                                      "aviso_fim")) -> str:
    """Forma larga para as unidades dadas: uma linha por intervalo do painel, uma coluna <coluna>__<unidade>.

    `unidades` = unidade → cruza 2018 (a escolha de quais unidades, por exemplo as N de maior volume, é de quem
    chama). Falso = a unidade existe na ponta e não teve item; nulo = não existe (mesma regra de `sql_componentes`).
    """
    sel = []
    for u, cruza in unidades.items():
        c = "true" if cruza else "false"
        cond = {"ini": _definida(c, "p.taxonomia_ini"), "fim": _definida(c, "p.taxonomia_fim")}
        cond["reteste"] = f"({cond['ini']} AND p.test_id_ultimo_reteste IS NOT NULL)"
        for col in colunas:
            ponta = col.split("_", 1)[1]
            sel.append(f"CASE WHEN {cond[ponta]} THEN coalesce(bool_or(l.{col}) FILTER (WHERE l.unidade = '{u}'), "
                       f"false) END AS {col}{SEPARADOR_LARGO}{u}")
    lista = ", ".join(f"'{u}'" for u in unidades)
    return f"""
    SELECT p.vehicle_id, p.test_id_ini,
           {", ".join(sel)}
    FROM {painel} p
    LEFT JOIN (SELECT * FROM {longo} WHERE unidade IN ({lista})) l USING (test_id_ini)
    GROUP BY p.vehicle_id, p.test_id_ini, p.taxonomia_ini, p.taxonomia_fim, p.test_id_ultimo_reteste
    """


# ------------------------------------------------------------------------------------------------------------------
# Aviso global da configuração final: no NT que abre o episódio de início e no que abre o t−1
# ------------------------------------------------------------------------------------------------------------------
ESQUEMA_AVISOS_R2: dict[str, tuple[str, str]] = {
    "vehicle_id": ("chave", ""),
    "test_id_ini": ("chave", "liga ao painel"),
    "n_avisos_ini": ("fora_da_a", "nº de itens A (qualquer rfr) no NT que abre o episódio de início; fica só "
                                  "para descrever: cauda longa, a configuração final usa houve_aviso_ini"),
    "houve_aviso_ini": ("preditor_a_r2", "algum item A no NT que abre o episódio de início"),
    "houve_aviso_anterior": ("preditor_a_r2", "algum item A no NT que abre o episódio t−1; nulo sem t−1"),
}


def preditores_a_r2() -> list[str]:
    """Colunas novas da configuração final; somam-se a `preditores_a()`, não a substituem."""
    return [c for esq in (ESQUEMA_R2, ESQUEMA_AVISOS_R2) for c, (p, _) in esq.items() if p == "preditor_a_r2"]


def sql_avisos_r2(painel: str, itens: str) -> str:
    """Aviso (item A) no NT que abre o episódio de início e no que abre o t−1, por intervalo.

    `painel` = saída de `sql_painel(..., r2=True)` (usa vehicle_id, test_id_ini, test_id_anterior), filtrada ou não:
    o t−1 vem de `test_id_anterior`, fixado no painel inteiro, e não de um lag sobre as linhas que chegam aqui.
    `itens` = (test_id, rfr_id, rfr_type_code) com os NT de `test_id_ini` e de `test_id_anterior`. Conta todo rfr,
    sem passar pelas unidades de componente; só o NT que abre (não o reteste), como `aviso_ini` em ESQUEMA_COMPONENTES.
    """
    tipos = ", ".join(f"'{t}'" for t in TIPOS_AVISO)
    return f"""
    WITH n AS (
        SELECT test_id, count(*) AS n FROM {itens}
        WHERE rfr_type_code IN ({tipos})
          AND test_id IN (SELECT test_id_ini FROM {painel} UNION SELECT test_id_anterior FROM {painel})
        GROUP BY test_id
    )
    SELECT p.vehicle_id, p.test_id_ini,
           coalesce(a.n, 0) AS n_avisos_ini,
           coalesce(a.n, 0) > 0 AS houve_aviso_ini,
           CASE WHEN p.test_id_anterior IS NOT NULL THEN coalesce(b.n, 0) > 0 END AS houve_aviso_anterior
    FROM {painel} p
    LEFT JOIN n a ON a.test_id = p.test_id_ini
    LEFT JOIN n b ON b.test_id = p.test_id_anterior
    """


# ------------------------------------------------------------------------------------------------------------------
# Aviso que some: as duas formas da configuração final, como colunas
# ------------------------------------------------------------------------------------------------------------------
# Notação: o intervalo abre no episódio t; t−1 e t−2 são os dois episódios anteriores do mesmo veículo (a janela fixa). Estado de uma unidade num NT, como na medição do aviso que some: falhou (item F ou P) > aviso
# (item A) > nada; o M fica de fora. "Sumiço" de a para b (dois episódios consecutivos) = alguma unidade está
# em AVISO no NT que abre a (A sem F nem P) e em NADA no NT que abre b (nem F, nem P, nem A). Só o NT que abre cada
# episódio conta (não o reteste), como `aviso_ini` e `houve_aviso_anterior`. Nenhuma coluna aqui conta desde o início
# da base (só o passado entra no treino): só t, t−1 e t−2.
FORMAS_AVISO_QUE_SOME = ("nenhum", "variavel", "recomeco")

ESQUEMA_AVISO_QUE_SOME: dict[str, tuple[str, str]] = {
    "vehicle_id": ("chave", ""),
    "test_id_ini": ("chave", "liga ao painel"),
    "aviso_sumiu_ini": ("preditor_a_aviso", "forma 'variavel': sumiço de t−1 para t; falso sem t−1 "
                                            "(sem categoria 'sem anterior', que marcaria quem entra tarde na base)"),
    "aviso_sumiu_anterior": ("flag", "sumiço de t−2 para t−1; falso sem t−2; só monta a janela da forma "
                                     "'recomeco', não é preditor"),
}

# Forma "recomeco": o sumiço em s corta em s a janela fixa, do carro inteiro. No intervalo que abre em t: sumiço em t (de t−1 para t) zera a janela; sumiço em t−1 (de t−2 para t−1)
# deixa só o t−1 nela; senão, nada muda. O efeito dura dois intervalos e não há contador desde o sumiço. Só as duas
# colunas da janela fixa mudam; reprovou_anterior, houve_aviso_anterior e anos_desde_inspecao_anterior
# ficam como estão. O corte vale para o carro inteiro, e as reprovações antes do sumiço saem da janela.
JANELA_RECOMECO: dict[str, str] = {
    "n_reprovados_2_anteriores": "(CASE WHEN coalesce(aviso_sumiu_ini, false) THEN 0 "
                                 "WHEN coalesce(aviso_sumiu_anterior, false) THEN coalesce(reprovou_anterior::INT, 0) "
                                 "ELSE n_reprovados_2_anteriores END)",
    "n_episodios_2_anteriores": "(CASE WHEN coalesce(aviso_sumiu_ini, false) THEN 0 "
                                "WHEN coalesce(aviso_sumiu_anterior, false) THEN 1 "
                                "ELSE n_episodios_2_anteriores END)",
}


def preditores_aviso_que_some(forma: str) -> list[str]:
    """Colunas que a forma acrescenta como preditor: 'variavel' → aviso_sumiu_ini; 'recomeco' e 'nenhum' → nenhuma
    (o recomeço só muda as duas colunas da janela, `JANELA_RECOMECO`)."""
    if forma not in FORMAS_AVISO_QUE_SOME:
        raise ValueError(f"forma do aviso que some deve ser uma de {FORMAS_AVISO_QUE_SOME}: {forma!r}")
    return ["aviso_sumiu_ini"] if forma == "variavel" else []


def sql_aviso_que_some(painel: str, itens: str, rfr_unidade: str) -> str:
    """Sumiço do aviso de t−1 para t e de t−2 para t−1, por intervalo (as duas formas do aviso que some).

    `painel` = saída de `sql_painel(..., r2=True)` **sem filtro** (usa vehicle_id, test_id_ini, test_id_anterior): o
    t−2 de um intervalo é o `test_id_anterior` da linha do t−1, que existe no painel inteiro (o t−1 nunca é o último
    episódio do carro, porque o t vem depois). Calculado antes do filtro de top-500 e de idade, pela mesma razão de
    `sql_avisos_r2`. `itens` = (test_id, rfr_id, rfr_type_code) com os NT que abrem os episódios (os `test_id_ini` do
    painel inteiro já os contêm); `rfr_unidade` = (rfr_id, unidade) de `unidades_componentes`.

    - aviso_sumiu_ini (forma "variavel"): alguma unidade em aviso no NT que abre t−1 e em nada no
      que abre t; falso sem t−1.
    - aviso_sumiu_anterior: o mesmo de t−2 para t−1; falso sem t−2. Só serve à forma "recomeco" (`JANELA_RECOMECO`).

    Unidade que não cruza 2018 só tem item na Diretiva; se está em aviso em t−1, t também é da Diretiva, então o "nada"
    em t não é falta da unidade na árvore legada.
    """
    falha = ", ".join(f"'{t}'" for t in TIPOS_FALHA)
    aviso = ", ".join(f"'{t}'" for t in TIPOS_AVISO)
    return f"""
    WITH ep AS (
        SELECT p.vehicle_id, p.test_id_ini, p.test_id_anterior AS t1, q.test_id_anterior AS t2
        FROM {painel} p LEFT JOIN {painel} q ON q.test_id_ini = p.test_id_anterior
    ), pares AS (  -- (NT que abre um episódio, NT que abre o seguinte)
        SELECT t1 AS antes, test_id_ini AS depois FROM ep WHERE t1 IS NOT NULL
        UNION SELECT t2, t1 FROM ep WHERE t2 IS NOT NULL
    ), nts AS (
        SELECT antes AS test_id FROM pares UNION SELECT depois FROM pares
    ), estado AS (  -- por NT e unidade: 1 menção basta (pelo rfr_type_code; M fora)
        SELECT i.test_id, m.unidade,
               bool_or(i.rfr_type_code IN ({falha})) AS falhou,
               bool_or(i.rfr_type_code IN ({aviso})) AS aviso
        FROM {itens} i
        JOIN {rfr_unidade} m USING (rfr_id)
        SEMI JOIN nts USING (test_id)
        GROUP BY ALL
    ), sumiu AS (
        SELECT DISTINCT pr.antes, pr.depois
        FROM pares pr
        JOIN estado a ON a.test_id = pr.antes AND a.aviso AND NOT a.falhou
        LEFT JOIN estado d ON d.test_id = pr.depois AND d.unidade = a.unidade AND (d.aviso OR d.falhou)
        WHERE d.test_id IS NULL
    )
    SELECT ep.vehicle_id, ep.test_id_ini,
           s0.antes IS NOT NULL AS aviso_sumiu_ini,
           s1.antes IS NOT NULL AS aviso_sumiu_anterior
    FROM ep
    LEFT JOIN sumiu s0 ON s0.antes = ep.t1 AND s0.depois = ep.test_id_ini
    LEFT JOIN sumiu s1 ON s1.antes = ep.t2 AND s1.depois = ep.t1
    """
