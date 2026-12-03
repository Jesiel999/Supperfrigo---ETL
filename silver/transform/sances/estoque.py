import logging

from repositories.sances.estoque_repository import materializar_silver

logger = logging.getLogger(__name__)


def processar_produtos_pendentes(tenant_id: int, **_compatibilidade) -> dict:
    """Materializa no Silver a posição atual já normalizada na Bronze."""
    resultado = materializar_silver(tenant_id)
    logger.info("[SILVER estoque] tenant=%s | %s", tenant_id, resultado)
    return resultado
