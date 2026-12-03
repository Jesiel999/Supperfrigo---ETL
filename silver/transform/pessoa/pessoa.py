import logging
from bronze.extract.utils import normalizar_cpf_cnpj
from database.mysql_connection import connection_mysql

logger = logging.getLogger(__name__)


def transformar_pessoa(raw: dict, tenant_id: int) -> list[dict]:
    
    sances = raw.get("sances", [])
    sults = raw.get("sults", [])

    por_cpf: dict[str, dict] = {}

    for p in sances:
        cpf = normalizar_cpf_cnpj(p.get("cpf_cnpj"))
        chave = cpf or f"sances:{p['codigo_cliente']}"
        registro = por_cpf.setdefault(chave, {"colaborador": 0})
        registro["cpf_cnpj"] = cpf or None
        registro["id_sances"] = p.get("codigo_cliente")
        registro["nome"] = p.get("nome_cliente")
        registro["sexo"] = (p.get("sexo") or "")[:1] or None

    for p in sults:
        cpf = normalizar_cpf_cnpj(p.get("cpf"))
        chave = cpf or f"sults:{p['id']}"
        registro = por_cpf.setdefault(chave, {})
        registro["cpf_cnpj"] = registro.get("cpf_cnpj") or cpf or None
        registro["id_sults"] = p.get("id")
        registro["colaborador"] = 1
        registro["nome"] = registro.get("nome") or p.get("nome")
        registro["sexo"] = registro.get("sexo") or (p.get("sexo") or "")[:1] or None

    resultado = list(por_cpf.values())
    # logger.info(
    #    f"[SILVER pessoa] tenant={tenant_id} | sances={len(sances)} "
    #    f"sults={len(sults)} unificados={len(resultado)}"
    #)
    return resultado


# ============================================================
# Caso pessoa não exista ele cadastra
# ============================================================

ORIGENS_PESSOA = {
    "SANCES": "id_sances",
    "SULTS": "id_sults",
}

COLUNAS_ORIGEM_PESSOA = {
    "SANCES": "codigo_sances",
    "SULTS": "codigo_sults",
}


def upsert_pessoa_faltante(
    registros: list[dict],
    sistema: str,
) -> dict:

    if not registros:
        return {"processados": 0}

    sistema = sistema.strip().upper()

    if sistema not in ORIGENS_PESSOA:
        raise ValueError(f"Sistema não suportado: {sistema}")

    chave_origem = ORIGENS_PESSOA[sistema]
    coluna_origem = COLUNAS_ORIGEM_PESSOA[sistema]

    conn = connection_mysql()
    cursor = conn.cursor()

    processados = 0

    try:
        sql = f"""
            INSERT INTO slv_pessoa (
                tenant_id,
                {coluna_origem},
                nome,
                cpf_cnpj,
                sexo,
                eh_colaborador
            )
            VALUES (%s, %s, %s, %s, %s, %s)

            ON DUPLICATE KEY UPDATE
                nome = VALUES(nome),
                cpf_cnpj = COALESCE(cpf_cnpj, VALUES(cpf_cnpj)),
                sexo = COALESCE(sexo, VALUES(sexo)),
                eh_colaborador = COALESCE(eh_colaborador, VALUES(eh_colaborador))
        """

        valores = []

        for pessoa in registros:
            codigo = pessoa.get(chave_origem)
            tenant_id = pessoa.get("tenant_id")
            nome = (pessoa.get("nome") or "").strip()

            if tenant_id is None or codigo is None or not nome:
                continue

            valores.append((
                tenant_id,
                codigo,
                nome,
                pessoa.get("cpf_cnpj"),
                pessoa.get("sexo"),
                pessoa.get("colaborador", 0),
            ))

        if valores:
            cursor.executemany(sql, valores)
            processados = len(valores)

        conn.commit()

        return {
            "sistema": sistema,
            "processados": processados,
            "linhas_afetadas": cursor.rowcount,
        }

    except Exception:
        conn.rollback()
        logger.exception("[PESSOAS] Erro no UPSERT")
        raise

    finally:
        cursor.close()
        conn.close()
