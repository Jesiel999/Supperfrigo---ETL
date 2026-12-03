import logging
from bronze.extract.utils import normalizar_cpf_cnpj
from database.mysql_connection import connection_mysql

logger = logging.getLogger(__name__)


def transformar_pessoa(raw: dict) -> list[dict]:
    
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
    cursor = conn.cursor(dictionary=True)

    processados = 0

    try:
        sql = f"""
            INSERT INTO slv_pessoa (
                {coluna_origem},
                nome,
                cpf_cnpj,
                sexo,
                eh_colaborador
            )
            VALUES (%s, %s, %s, %s, %s)

            ON DUPLICATE KEY UPDATE
                nome = VALUES(nome),
                cpf_cnpj = COALESCE(cpf_cnpj, VALUES(cpf_cnpj)),
                sexo = COALESCE(sexo, VALUES(sexo)),
                eh_colaborador = COALESCE(eh_colaborador, VALUES(eh_colaborador))
        """

        valores = []
        afetados_total = 0

        for pessoa in registros:
            codigo = pessoa.get(chave_origem)
            nome = (pessoa.get("nome") or "").strip()

            if codigo is None or not nome:
                continue

            cpf_cnpj = normalizar_cpf_cnpj(pessoa.get("cpf_cnpj")) or None

            # Se a chave da origem ainda não existe, associe-a ao cadastro
            # global com o mesmo CPF/CNPJ antes de inserir uma nova pessoa.
            # As duas leituras são bloqueadas para evitar dois upserts
            # concorrentes unirem/duplicarem o mesmo cadastro.
            existente = None
            cursor.execute(
                f"SELECT id FROM slv_pessoa WHERE {coluna_origem} = %s LIMIT 1 FOR UPDATE",
                (codigo,),
            )
            existente = cursor.fetchone()

            if existente is None and cpf_cnpj:
                cursor.execute(
                    "SELECT id FROM slv_pessoa WHERE cpf_cnpj = %s LIMIT 1 FOR UPDATE",
                    (cpf_cnpj,),
                )
                existente = cursor.fetchone()

            if existente is not None:
                cursor.execute(
                    f"""
                    UPDATE slv_pessoa
                    SET {coluna_origem} = COALESCE({coluna_origem}, %s),
                        nome = COALESCE(NULLIF(%s, ''), nome),
                        cpf_cnpj = COALESCE(cpf_cnpj, %s),
                        sexo = COALESCE(sexo, %s),
                        eh_colaborador = CASE
                            WHEN %s = 1 THEN 1
                            ELSE COALESCE(eh_colaborador, 0)
                        END,
                        atualizado_em = NOW()
                    WHERE id = %s
                    """,
                    (
                        codigo,
                        nome,
                        cpf_cnpj,
                        pessoa.get("sexo"),
                        int(bool(pessoa.get("colaborador", 0))),
                        existente["id"],
                    ),
                )
                processados += 1
                afetados_total += cursor.rowcount
                continue

            # Quando não há documento, não há chave segura para unir os
            # cadastros. Evite sobrescrever um CPF/CNPJ já associado a outra
            # pessoa; o índice único por documento garante a idempotência.

            valores.append((
                codigo,
                nome,
                cpf_cnpj,
                pessoa.get("sexo"),
                pessoa.get("colaborador", 0),
            ))

        if valores:
            cursor.executemany(sql, valores)
            processados += len(valores)
            afetados_total += cursor.rowcount

        conn.commit()

        return {
            "sistema": sistema,
            "processados": processados,
            "linhas_afetadas": afetados_total,
        }

    except Exception:
        conn.rollback()
        logger.exception("[PESSOAS] Erro no UPSERT")
        raise

    finally:
        cursor.close()
        conn.close()
