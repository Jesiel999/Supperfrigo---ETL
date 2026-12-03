import logging

from core.pipeline import Pipeline
from core.step import Step
from database.mysql_connection import connection_mysql
from bronze.extract.sances.financeiro import (
    LIMIT_FINANCEIRO,
    extrair_financeiro_sances,
)
from silver.transform.sances.financeiro import transformar_financeiro, transformar_recebimentos
from config.settings import URL_SANCES_FINANCEIRO, REQUEST_TIMEOUT, RATE_LIMIT_SLEEP, SLEEP_REQUEST
from repositories.offset_repository import ler_offset
from repositories.sances.financeiro_repository import buscar_raw_para_transform, upsert_slv_financeiro_titulo, buscar_brz_sances_financeiro_recebimento_para_transform, upsert_slv_financeiro_recebimento, buscar_datas_movimentacao_por_titulo
from repositories.tenant_repository import buscar_token_por_nome
from silver.transform.pessoa.pessoa import upsert_pessoa_faltante

logger = logging.getLogger(__name__)

# ── Steps ─────────────────────────────────────────────────────

class StepExtrairFinanceiro(Step):
    """Bronze: extrai da API Sances e grava em brz_sances_financeiro_titulo com tenant_id."""

    def __init__(
        self,
        tenant_id:          int,
        token:              str,
        origem: str,
        limit: int = LIMIT_FINANCEIRO,
        offset_inicial: int | None = None,
        filtros: dict | None = None,
    ):
        super().__init__("ExtrairFinanceiro")
        self.tenant_id          = tenant_id
        self.token       = token
        self.origem = origem
        self.limit = limit
        self.offset_inicial = offset_inicial
        self.filtros = filtros

    def execute(self, context: dict) -> dict:
        resultado = extrair_financeiro_sances(
            tenant_id=self.tenant_id,
            origem=self.origem,
            token=self.token,
            limit=self.limit,
            offset_inicial=self.offset_inicial,
            filtros=self.filtros,
        )

        context["bronze_financeiro_resultado"] = resultado

        context["tenant_id"] = self.tenant_id

        return context


class StepTransformarFinanceiro(Step):
    def __init__(self):
        super().__init__("TransformarFinanceiro")


    def execute(self, context: dict) -> dict:
        tenant_id = context["tenant_id"]

        logger.info(
            "[FINANCEIRO] Iniciando transformação | tenant=%s",
            tenant_id,
        )

        # --------------------------------------------------
        # 1. TÍTULOS - BRONZE
        # --------------------------------------------------

        mapa_movimentacao = buscar_datas_movimentacao_por_titulo(tenant_id)

        registros_raw = buscar_raw_para_transform(tenant_id=tenant_id)

        logger.info(
            "[FINANCEIRO] Títulos encontrados na Bronze | total=%s",
            len(registros_raw),
        )

        # --------------------------------------------------
        # 1.1. SINCRONIZAR PESSOAS DA SANCES
        # --------------------------------------------------

        pessoas = []

        for registro in registros_raw:

            codigo_pessoa = registro.get("codigo_pessoa")
            nome_pessoa = registro.get("nome_pessoa")

            if codigo_pessoa is None or not nome_pessoa:
                continue

            pessoas.append({
                "tenant_id": tenant_id,
                "id_sances": codigo_pessoa,
                "nome": nome_pessoa,
                "colaborador": 0,
            })

        # Remover duplicidades
        pessoas_unicas = {
            p["id_sances"]: p
            for p in pessoas
        }

        resultado_pessoas = upsert_pessoa_faltante(
            registros=list(pessoas_unicas.values()),
            sistema="SANCES",
        )

        context["silver_pessoas_resultado"] = resultado_pessoas

        logger.info(
            "[PESSOAS] Sincronização concluída | resultado=%s",
            resultado_pessoas,
        )

        # --------------------------------------------------
        # 1.2. TRANSFORMAR TÍTULOS
        # --------------------------------------------------

        registros_bi = transformar_financeiro(
            registros_raw,
            tenant_id=tenant_id,
            mapa_movimentacao=mapa_movimentacao,
        )

        # --------------------------------------------------
        # 1.3. UPSERT TÍTULOS
        # --------------------------------------------------

        resultado = upsert_slv_financeiro_titulo(registros_bi)

        context["silver_financeiro_resultado"] = resultado

        # --------------------------------------------------
        # 2. RECEBIMENTOS - BRONZE
        # --------------------------------------------------

        registros_recebimentos_raw = (
            buscar_brz_sances_financeiro_recebimento_para_transform(
                tenant_id=tenant_id
            )
        )

        logger.info(
            "[FINANCEIRO] Recebimentos encontrados na Bronze | total=%s",
            len(registros_recebimentos_raw),
        )

        # --------------------------------------------------
        # 2.1. TRANSFORMAR RECEBIMENTOS
        # --------------------------------------------------

        registros_recebimentos_bi = transformar_recebimentos(
            registros_raw=registros_recebimentos_raw,
            tenant_id=tenant_id,
        )

        # --------------------------------------------------
        # 2.2. UPSERT RECEBIMENTOS
        # --------------------------------------------------

        resultado_recebimentos = upsert_slv_financeiro_recebimento(
            registros_recebimentos_bi
        )

        context["silver_recebimentos_resultado"] = resultado_recebimentos

        return context

# ── Interface pública ─────────────────────────────────────────

def executar_pipeline_financeiro(
    tenant_id: int,
    origem: str,
    data_vencimento_inicial: str | None = None,
    data_vencimento_final: str | None = None,
    data_insercao_inicial: str | None = None,
    data_insercao_final: str | None = None,
    codigo_situacao: str | None = None,
    limit: int = LIMIT_FINANCEIRO,
    offset_inicial: int | None = None,
) -> dict:

    token = buscar_token_por_nome("SANCES_TOKEN", tenant_id=tenant_id)
    if not token:
        raise ValueError("Token SANCES_TOKEN não encontrado (ou inativo) em tenant_config.")

    filtros: dict = {}
    if data_vencimento_inicial:
        filtros["data_vencimento_inicial"] = data_vencimento_inicial
    if data_vencimento_final:
        filtros["data_vencimento_final"] = data_vencimento_final
    if data_insercao_inicial:
        filtros["data_insercao_inicial"] = data_insercao_inicial
    if data_insercao_final:
        filtros["data_insercao_final"] = data_insercao_final
    if codigo_situacao:
        filtros["codigo_situacao"] = codigo_situacao

    offset = ler_offset(
        tenant_id=tenant_id,
        origem=origem,
        offset_inicial=offset_inicial,
    )

    conn = connection_mysql()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, offset_atual
            FROM pipeline_offset
            WHERE tenant_id = %s AND origem = %s
            LIMIT 1
            """,
            (tenant_id, origem),
        )
        pipeline_offset = cursor.fetchone()
    finally:
        cursor.close()
        conn.close()

    if not pipeline_offset:
        raise RuntimeError(
            f"Registro pipeline_offset não encontrado para tenant={tenant_id}, origem={origem}."
        )

    pipeline = (
        Pipeline(f"FinanceiroPipeline-tenant{tenant_id}-{origem}")
        .add_step(StepExtrairFinanceiro(
            tenant_id=tenant_id,
            token=token,
            origem=origem,
            limit=limit,
            offset_inicial=offset,
            filtros=filtros,
        ))
        .add_step(StepTransformarFinanceiro())
    )

    return pipeline.run({
        "tenant_id": tenant_id,
        "pipeline_offset_id": pipeline_offset["id"],
        "offset_inicial": offset,
        "origem": origem,
        "endpoint": URL_SANCES_FINANCEIRO,
    })
