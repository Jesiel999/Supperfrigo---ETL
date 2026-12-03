import logging
from datetime import datetime

from database.mysql_connection import connection_mysql

logger = logging.getLogger(__name__)


def _upsert_lote(cursor, tabela: str, colunas: tuple[str, ...], chaves: tuple[str, ...], linhas: list[dict]) -> None:
    if not linhas:
        return
    nomes = ", ".join(f"`{nome}`" for nome in colunas)
    placeholders = ", ".join(["%s"] * len(colunas))
    updates = ", ".join(
        f"`{nome}` = VALUES(`{nome}`)" for nome in colunas if nome not in chaves
    )
    sql = (
        f"INSERT INTO `{tabela}` ({nomes}) VALUES ({placeholders}) "
        f"ON DUPLICATE KEY UPDATE {updates}"
    )
    cursor.executemany(sql, [tuple(linha.get(nome) for nome in colunas) for linha in linhas])


COLUNAS_PRODUTO = (
    "tenant_id", "codigo_raw", "descricao", "referencia", "referencia_fabrica",
    "endereco_setor", "endereco_rua", "endereco_andar", "sigla_unidade_medida",
    "descricao_unidade_medida", "codigo_categoria", "descricao_categoria",
    "descricao_grupo", "descricao_subgrupo", "codigo_ean", "codigo_barras",
    "ativo", "atualizado_em",
)
COLUNAS_PRECO = (
    "tenant_id", "codigo_produto", "codigo_empresa", "cnpj", "nome_razao",
    "nome_fantasia", "apelido", "custo_medio", "venda_varejo", "venda_atacado",
    "venda_ecommerce", "garantia", "sugerido", "reposicao", "promocao",
    "personalizado1", "personalizado3", "atualizado_em",
)
COLUNAS_QUANTIDADE = (
    "tenant_id", "codigo_produto", "codigo_empresa", "cnpj", "nome_razao",
    "nome_fantasia", "apelido", "qtd_estoque", "qtd_aplicadas", "qtd_reservada",
    "qtd_transito", "qtd_pedido", "qtd_bo", "atualizado_em",
)
COLUNAS_MODELO = (
    "tenant_id", "codigo_produto", "codigo_modelo", "descricao_modelo", "atualizado_em",
)


def salvar_pagina_raw(tenant_id: int, offset_pagina: int, itens: list[dict]) -> None:
    """Upsert da posição atual nas tabelas Bronze do schema versionado."""
    if not itens:
        return

    agora = datetime.now()
    produtos, precos, quantidades, modelos = [], [], [], []
    for item in itens:
        codigo = item.get("codigo")
        if codigo is None:
            logger.warning("Produto sem código ignorado no estoque Sances (tenant=%s).", tenant_id)
            continue

        ref_fabrica = item.get("referenciaFabrica")
        if isinstance(ref_fabrica, list):
            ref_fabrica = ";".join(str(valor) for valor in ref_fabrica if valor is not None)

        produtos.append({
            "tenant_id": tenant_id,
            "codigo_raw": codigo,
            "descricao": item.get("descricao"),
            "referencia": item.get("referencia"),
            "referencia_fabrica": ref_fabrica,
            "endereco_setor": item.get("endereco_setor"),
            "endereco_rua": item.get("endereco_rua"),
            "endereco_andar": item.get("endereco_andar"),
            "sigla_unidade_medida": item.get("siglaUnidadeMedida"),
            "descricao_unidade_medida": item.get("descricaoUnidadeMedida"),
            "codigo_categoria": item.get("codigoCategoria"),
            "descricao_categoria": item.get("descricaoCategoria"),
            "descricao_grupo": item.get("descricaoGrupo"),
            "descricao_subgrupo": item.get("descricaoSubGrupo"),
            "codigo_ean": item.get("codigoEAN"),
            "codigo_barras": item.get("codigoBarras"),
            "ativo": item.get("ativo"),
            "atualizado_em": agora,
        })

        for preco in item.get("precos") or []:
            if preco.get("codigoEmpresa") is None:
                continue
            precos.append({
                "tenant_id": tenant_id,
                "codigo_produto": codigo,
                "codigo_empresa": preco.get("codigoEmpresa"),
                "cnpj": preco.get("cnpj"),
                "nome_razao": preco.get("nomeRazao"),
                "nome_fantasia": preco.get("nomeFantasia"),
                "apelido": preco.get("apelido"),
                "custo_medio": preco.get("custoMedio"),
                "venda_varejo": preco.get("vendaVarejo"),
                "venda_atacado": preco.get("vendaAtacado"),
                "venda_ecommerce": preco.get("vendaEcommerce"),
                "garantia": preco.get("garantia"),
                "sugerido": preco.get("sugerido"),
                "reposicao": preco.get("reposicao"),
                "promocao": preco.get("promocao"),
                "personalizado1": preco.get("personalizado1"),
                "personalizado3": preco.get("personalizado3"),
                "atualizado_em": agora,
            })

        for saldo in item.get("estoque") or []:
            if saldo.get("codigoEmpresa") is None:
                continue
            quantidades.append({
                "tenant_id": tenant_id,
                "codigo_produto": codigo,
                "codigo_empresa": saldo.get("codigoEmpresa"),
                "cnpj": saldo.get("cnpj"),
                "nome_razao": saldo.get("nomeRazao"),
                "nome_fantasia": saldo.get("nomeFantasia"),
                "apelido": saldo.get("apelido"),
                "qtd_estoque": saldo.get("qtdEstoque"),
                "qtd_aplicadas": saldo.get("qtdAplicadas"),
                "qtd_reservada": saldo.get("qtdReservada"),
                "qtd_transito": saldo.get("qtdTransito"),
                "qtd_pedido": saldo.get("qtdPedido"),
                "qtd_bo": saldo.get("qtdBO"),
                "atualizado_em": agora,
            })

        for modelo in item.get("modeloVeiculo") or []:
            if modelo.get("codigoModelo") is None:
                continue
            modelos.append({
                "tenant_id": tenant_id,
                "codigo_produto": codigo,
                "codigo_modelo": modelo.get("codigoModelo"),
                "descricao_modelo": modelo.get("descricaoModelo"),
                "atualizado_em": agora,
            })

    conn = connection_mysql()
    cursor = conn.cursor()
    try:
        _upsert_lote(cursor, "brz_sances_estoque_pecas", COLUNAS_PRODUTO,
                     ("tenant_id", "codigo_raw"), produtos)
        _upsert_lote(cursor, "brz_sances_estoque_preco", COLUNAS_PRECO,
                     ("tenant_id", "codigo_produto", "codigo_empresa"), precos)
        _upsert_lote(cursor, "brz_sances_estoque_quantidade_pecas", COLUNAS_QUANTIDADE,
                     ("tenant_id", "codigo_produto", "codigo_empresa"), quantidades)
        _upsert_lote(cursor, "brz_sances_estoque_modelo_veiculo", COLUNAS_MODELO,
                     ("tenant_id", "codigo_produto", "codigo_modelo"), modelos)
        conn.commit()
    except Exception:
        conn.rollback()
        logger.exception("Falha ao gravar página Bronze de estoque (tenant=%s, página=%s).", tenant_id, offset_pagina)
        raise
    finally:
        cursor.close()
        conn.close()


def materializar_silver(tenant_id: int) -> dict[str, int]:
    """Reconstrói o saldo Silver do tenant a partir do estado corrente Bronze, sem DELETE."""
    conn = connection_mysql()
    cursor = conn.cursor()
    try:
        # A dimensão de empresa atual é global por codigo_empresa no schema legado.
        cursor.execute(
            """
            INSERT INTO slv_empresa (codigo_empresa, nome_empresa)
            SELECT empresa.codigo_empresa, MAX(empresa.nome_empresa)
            FROM (
                SELECT codigo_empresa, COALESCE(nome_fantasia, nome_razao, apelido) AS nome_empresa
                FROM brz_sances_estoque_quantidade_pecas WHERE tenant_id = %s
                UNION ALL
                SELECT codigo_empresa, COALESCE(nome_fantasia, nome_razao, apelido) AS nome_empresa
                FROM brz_sances_estoque_preco WHERE tenant_id = %s
            ) AS empresa
            GROUP BY empresa.codigo_empresa
            ON DUPLICATE KEY UPDATE nome_empresa = COALESCE(VALUES(nome_empresa), nome_empresa)
            """,
            (tenant_id, tenant_id),
        )

        statements = {
            "produtos": """
                INSERT INTO slv_estoque_produto
                    (tenant_id, codigo_produto, descricao, referencia, referencia_fabrica,
                     codigo_ean, codigo_barras, sigla_unidade_medida, descricao_unidade_medida,
                     codigo_categoria, descricao_categoria, descricao_grupo, descricao_subgrupo,
                     endereco_setor, endereco_rua, endereco_andar, ativo, atualizado_em)
                SELECT tenant_id, codigo_raw, descricao, referencia, referencia_fabrica,
                       codigo_ean, codigo_barras, sigla_unidade_medida, descricao_unidade_medida,
                       codigo_categoria, descricao_categoria, descricao_grupo, descricao_subgrupo,
                       endereco_setor, endereco_rua, endereco_andar, ativo, atualizado_em
                FROM brz_sances_estoque_pecas WHERE tenant_id = %s
                ON DUPLICATE KEY UPDATE descricao=VALUES(descricao), referencia=VALUES(referencia),
                    referencia_fabrica=VALUES(referencia_fabrica), codigo_ean=VALUES(codigo_ean),
                    codigo_barras=VALUES(codigo_barras), sigla_unidade_medida=VALUES(sigla_unidade_medida),
                    descricao_unidade_medida=VALUES(descricao_unidade_medida),
                    codigo_categoria=VALUES(codigo_categoria), descricao_categoria=VALUES(descricao_categoria),
                    descricao_grupo=VALUES(descricao_grupo), descricao_subgrupo=VALUES(descricao_subgrupo),
                    endereco_setor=VALUES(endereco_setor), endereco_rua=VALUES(endereco_rua),
                    endereco_andar=VALUES(endereco_andar), ativo=VALUES(ativo), atualizado_em=VALUES(atualizado_em)
            """,
            "precos": """
                INSERT INTO slv_estoque_preco
                    (tenant_id, codigo_produto, codigo_empresa, cnpj, custo_medio, venda_varejo,
                     venda_atacado, venda_ecommerce, garantia, sugerido, reposicao, promocao,
                     personalizado1, personalizado3, atualizado_em)
                SELECT tenant_id, codigo_produto, codigo_empresa, cnpj, custo_medio, venda_varejo,
                       venda_atacado, venda_ecommerce, garantia, sugerido, reposicao, promocao,
                       personalizado1, personalizado3, atualizado_em
                FROM brz_sances_estoque_preco WHERE tenant_id = %s
                ON DUPLICATE KEY UPDATE cnpj=VALUES(cnpj), custo_medio=VALUES(custo_medio),
                    venda_varejo=VALUES(venda_varejo), venda_atacado=VALUES(venda_atacado),
                    venda_ecommerce=VALUES(venda_ecommerce), garantia=VALUES(garantia),
                    sugerido=VALUES(sugerido), reposicao=VALUES(reposicao), promocao=VALUES(promocao),
                    personalizado1=VALUES(personalizado1), personalizado3=VALUES(personalizado3),
                    atualizado_em=VALUES(atualizado_em)
            """,
            "quantidades": """
                INSERT INTO slv_estoque_quantidade
                    (tenant_id, codigo_produto, codigo_empresa, cnpj, nome_razao, nome_fantasia,
                     apelido, qtd_estoque, qtd_aplicadas, qtd_reservada, qtd_transito, qtd_pedido,
                     qtd_bo, atualizado_em)
                SELECT tenant_id, codigo_produto, codigo_empresa, cnpj, nome_razao, nome_fantasia,
                       apelido, COALESCE(qtd_estoque, 0), COALESCE(qtd_aplicadas, 0),
                       COALESCE(qtd_reservada, 0), COALESCE(qtd_transito, 0), COALESCE(qtd_pedido, 0),
                       COALESCE(qtd_bo, 0), atualizado_em
                FROM brz_sances_estoque_quantidade_pecas WHERE tenant_id = %s
                ON DUPLICATE KEY UPDATE cnpj=VALUES(cnpj), nome_razao=VALUES(nome_razao),
                    nome_fantasia=VALUES(nome_fantasia), apelido=VALUES(apelido),
                    qtd_estoque=VALUES(qtd_estoque), qtd_aplicadas=VALUES(qtd_aplicadas),
                    qtd_reservada=VALUES(qtd_reservada), qtd_transito=VALUES(qtd_transito),
                    qtd_pedido=VALUES(qtd_pedido), qtd_bo=VALUES(qtd_bo), atualizado_em=VALUES(atualizado_em)
            """,
            "modelos": """
                INSERT INTO slv_estoque_modelo_veiculo
                    (tenant_id, codigo_modelo, descricao_modelo, atualizado_em)
                SELECT tenant_id, codigo_modelo, MAX(descricao_modelo), MAX(COALESCE(atualizado_em, NOW()))
                FROM brz_sances_estoque_modelo_veiculo
                WHERE tenant_id = %s AND codigo_modelo IS NOT NULL
                GROUP BY tenant_id, codigo_modelo
                ON DUPLICATE KEY UPDATE descricao_modelo=VALUES(descricao_modelo),
                    atualizado_em=VALUES(atualizado_em)
            """,
        }
        counts = {}
        for name, sql in statements.items():
            cursor.execute(sql, (tenant_id,))
            cursor.execute(
                f"SELECT COUNT(*) FROM {'brz_sances_estoque_pecas' if name == 'produtos' else 'brz_sances_estoque_preco' if name == 'precos' else 'brz_sances_estoque_quantidade_pecas' if name == 'quantidades' else 'brz_sances_estoque_modelo_veiculo'} WHERE tenant_id = %s",
                (tenant_id,),
            )
            counts[name] = int(cursor.fetchone()[0])
        conn.commit()
        return counts
    except Exception:
        conn.rollback()
        logger.exception("Falha ao materializar estoque Silver (tenant=%s).", tenant_id)
        raise
    finally:
        cursor.close()
        conn.close()
