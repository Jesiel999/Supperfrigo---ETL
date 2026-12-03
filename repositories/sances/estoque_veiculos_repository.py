import time

from database.mysql_connection import connection_mysql
from core.logger import get_layer_logger

logger = get_layer_logger("bronze", "estoque_veiculos_repository")

BATCH_COMMIT = 500

# Quantos erros de INSERT são logados com detalhe por chamada (o resto só conta).
MAX_ERROS_LOG = 5


def _resultado_vazio() -> dict:
    return {"inseridos": 0, "atualizados": 0, "ignorados": 0, "erros": 0}


# ============================================================
# UPSERT GENÉRICO
# ============================================================

def _upsert(
    tabela: str,
    registros: list[dict],
    chave: str,
    excluir_update: tuple,
    extra_update: str | None = None,
) -> dict:

    resultado = _resultado_vazio()

    if not registros:
        logger.debug(f"[{tabela}] upsert sem registros — nada a gravar")
        return resultado

    inicio = time.perf_counter()
    invalidos = 0

    colunas = list(registros[0].keys())
    placeholders = [f"%({c})s" for c in colunas]
    updates = [f"{c}=VALUES({c})" for c in colunas if c not in excluir_update]

    if extra_update:
        updates.append(extra_update)

    sql = f"""
        INSERT INTO {tabela} ({', '.join(colunas)})
        VALUES ({', '.join(placeholders)})
        ON DUPLICATE KEY UPDATE {', '.join(updates)}
    """

    logger.debug(f"[{tabela}] upsert iniciado: {len(registros)} registros, {len(colunas)} colunas")
    logger.debug(f"[{tabela}] SQL:\n{sql}")
    logger.debug(f"[{tabela}] primeiro registro: {registros[0]}")

    conn = connection_mysql()
    cursor = conn.cursor()

    try:
        for i, item in enumerate(registros, start=1):

            if item.get("tenant_id") is None or not item.get(chave):
                resultado["ignorados"] += 1
                invalidos += 1
                logger.debug(
                    f"[{tabela}] registro #{i} inválido "
                    f"(tenant_id={item.get('tenant_id')!r}, {chave}={item.get(chave)!r}) — ignorado"
                )
                continue

            try:
                if not conn.is_connected():
                    logger.warning(f"[{tabela}] conexão perdida no registro #{i}; reconectando")
                    conn.reconnect(attempts=3, delay=5)
                    cursor = conn.cursor()

                cursor.execute(sql, item)

                if cursor.rowcount == 1:
                    resultado["inseridos"] += 1
                elif cursor.rowcount == 0:
                    resultado["ignorados"] += 1
                else:
                    resultado["atualizados"] += 1

            except Exception as e:
                resultado["erros"] += 1
                if resultado["erros"] <= MAX_ERROS_LOG:
                    logger.error(
                        f"[{tabela}] erro no upsert {chave}={item.get(chave)} "
                        f"(registro #{i}): {type(e).__name__}: {e}"
                    )

            if i % BATCH_COMMIT == 0:
                conn.commit()
                logger.debug(f"[{tabela}] commit parcial: {i}/{len(registros)} registros")

        conn.commit()

    finally:
        cursor.close()
        conn.close()

    omitidos = resultado["erros"] - MAX_ERROS_LOG
    if omitidos > 0:
        logger.error(f"[{tabela}] +{omitidos} erros omitidos deste upsert")

    logger.info(
        f"[{tabela}] upsert concluído em {time.perf_counter() - inicio:.2f}s | "
        f"recebidos={len(registros)} inseridos={resultado['inseridos']} "
        f"atualizados={resultado['atualizados']} "
        f"ignorados={resultado['ignorados']} (inválidos={invalidos}) "
        f"erros={resultado['erros']}"
    )

    return resultado


# ============================================================
# ESTOQUE RAW
# ============================================================

def salvar_pagina_raw(tenant_id: int, itens: list[dict]) -> dict:
    logger.debug(f"[salvar_pagina_raw] tenant={tenant_id} | {len(itens)} veículos na página")

    for item in itens:
        item["tenant_id"] = tenant_id

    return upsert_brz_sances_estoque_veiculo(itens)

    if resultado["erros"] > 0:
        raise RuntimeError(
            f"Falha ao gravar estoque Bronze: "
            f"{resultado['erros']} erros em {len(itens)} registros."
        )

    return resultado


def upsert_brz_sances_estoque_veiculo(registros: list[dict]) -> dict:
    return _upsert(
        tabela="brz_sances_estoque_veiculo",
        registros=registros,
        chave="codigo",
        excluir_update=("tenant_id", "codigo"),
    )


def upsert_slv_veiculo_sances(
    registros_raw: list[dict],
    tenant_id: int,
) -> dict:
    """Garante o pai de cada veículo Sances exigido pela FK do estoque Silver."""
    resultado = _resultado_vazio()
    linhas = []
    codigos_vistos = set()

    for raw in registros_raw:
        codigo = raw.get("codigo")
        if codigo is None or codigo in codigos_vistos:
            continue
        codigos_vistos.add(codigo)
        linhas.append({
            "tenant_id": tenant_id,
            "id_sances": codigo,
            "placa": str(raw["placa"])[:20] if raw.get("placa") is not None else None,
            "chassi": str(raw["chassi"])[:20] if raw.get("chassi") is not None else None,
            "descricao_modelo": str(raw["modelo"])[:50] if raw.get("modelo") is not None else None,
            "condicao": str(raw["condicao"])[:20] if raw.get("condicao") is not None else None,
            "ano_fabricacao": raw.get("ano_fabricacao"),
            "ano_modelo": raw.get("ano_modelo"),
        })

    if not linhas:
        return resultado

    colunas = list(linhas[0])
    placeholders = [f"%({coluna})s" for coluna in colunas]
    atualizacoes = [
        f"{coluna}=COALESCE(VALUES({coluna}), {coluna})"
        for coluna in colunas
        if coluna not in ("tenant_id", "id_sances")
    ]
    sql = f"""
        INSERT INTO slv_veiculo ({', '.join(colunas)})
        VALUES ({', '.join(placeholders)})
        ON DUPLICATE KEY UPDATE {', '.join(atualizacoes)}
    """

    conn = connection_mysql()
    cursor = conn.cursor()
    try:
        for i, linha in enumerate(linhas, start=1):
            try:
                cursor.execute(sql, linha)
                if cursor.rowcount == 1:
                    resultado["inseridos"] += 1
                elif cursor.rowcount == 2:
                    resultado["atualizados"] += 1
                else:
                    resultado["ignorados"] += 1
            except Exception as exc:
                resultado["erros"] += 1
                if resultado["erros"] <= MAX_ERROS_LOG:
                    logger.error(
                        "[slv_veiculo] erro ao sincronizar id_sances=%s "
                        "tenant=%s: %s: %s",
                        linha["id_sances"],
                        tenant_id,
                        type(exc).__name__,
                        exc,
                    )

            if i % BATCH_COMMIT == 0:
                conn.commit()

        conn.commit()
    finally:
        cursor.close()
        conn.close()

    return resultado


# ============================================================
# BUSCAR RAW PARA TRANSFORM
# ============================================================


def buscar_raw_para_transform(
    tenant_id: int,
    somente_nao_transformados: bool = True,
) -> list[dict]:

    inicio = time.perf_counter()

    conn = connection_mysql()
    cursor = conn.cursor(dictionary=True)

    try:
        if somente_nao_transformados:
            cursor.execute(
                """
                SELECT er.*
                FROM brz_sances_estoque_veiculo er
                LEFT JOIN slv_estoque_veiculo eb
                    ON eb.tenant_id = er.tenant_id
                   AND eb.codigo_origem = er.codigo
                WHERE er.tenant_id = %s
                  AND (
                        eb.codigo_origem IS NULL
                     OR er.atualizado_em > eb.atualizado_em
                  )
                ORDER BY er.codigo ASC
                """,
                (tenant_id,),
            )
        else:
            cursor.execute(
                """
                SELECT *
                FROM brz_sances_estoque_veiculo
                WHERE tenant_id = %s
                ORDER BY codigo ASC
                """,
                (tenant_id,),
            )

        linhas = cursor.fetchall()

        logger.info(
            f"[brz_sances_estoque_veiculo] {len(linhas)} registros para transformar "
            f"(tenant={tenant_id}, somente_nao_transformados={somente_nao_transformados}) "
            f"em {time.perf_counter() - inicio:.2f}s"
        )

        return linhas

    finally:
        cursor.close()
        conn.close()


# ============================================================
# ESTOQUE BI
# ============================================================

def upsert_slv_estoque_veiculo(registros: list[dict]) -> dict:

    return _upsert(
        tabela="slv_estoque_veiculo",
        registros=registros,
        chave="codigo_origem",
        excluir_update=("tenant_id", "codigo_origem"),
    )
