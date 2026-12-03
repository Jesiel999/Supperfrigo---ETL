from config.settings import SANCES_TOKEN, URL_SANCES_ESTOQUE, REQUEST_TIMEOUT, SLEEP_REQUEST
from core.logger import get_layer_logger
from bronze.extract._base import extrair_paginado_sem_filtro
from repositories.sances.estoque_repository import salvar_pagina_raw

logger = get_layer_logger("bronze", "estoque_sances")

ORIGEM = "estoque_sances"

LIMITE_MAXIMO = 200


def extrair_estoque_sances(
    tenant_id: int,
    token: str | None = None,
    limit: int = LIMITE_MAXIMO,
    offset_inicial: int | None = None,
    filtros: dict | None = None,
) -> dict:
    if not 1 <= limit <= LIMITE_MAXIMO:
        raise ValueError(f"limit deve estar entre 1 e {LIMITE_MAXIMO} para o endpoint de estoque Sances.")

    token = token or SANCES_TOKEN
    if not token:
        raise ValueError("Token Sances não configurado para a extração de estoque.")
    headers = {"Authorization": f"Bearer {token}"}
    extra_params = filtros or {}

    def _persistir_pagina(itens: list[dict], offset: int, limit_usado: int) -> None:
        salvar_pagina_raw(
            tenant_id=tenant_id,
            offset_pagina=offset,
            itens=itens,
        )

    return extrair_paginado_sem_filtro(
        url=URL_SANCES_ESTOQUE,
        headers=headers,
        origem=ORIGEM,
        tenant_id=tenant_id,
        on_page=_persistir_pagina,
        logger=logger,
        limit=limit,
        offset_inicial=offset_inicial,
        extra_params=extra_params,
        timeout=REQUEST_TIMEOUT,
        # A rota permite 60 chamadas por hora. Aplica margem pequena para
        # evitar exceder a cota por diferenças de relógio ou repetição.
        sleep_request=max(SLEEP_REQUEST, 61.0),
    )
