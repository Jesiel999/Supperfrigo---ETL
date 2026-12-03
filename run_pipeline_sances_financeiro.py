# run_pipeline_sances_financeiro.py — DIÁRIO (07h–19h)
from datetime import datetime
import calendar

from config.logging import setup_logging
from pipelines.financeiro_pipeline import executar_pipeline_financeiro

setup_logging()

# Cada modo utiliza um filtro de data diferente.
MODOS_DIARIO = ["baixa", "insercao"]


def executar_sances_diario():
    hoje = datetime.now()
    primeiro_dia = hoje.replace(day=1)
    mes_destino = hoje.month + 2
    ano_destino = hoje.year + (mes_destino - 1) // 12
    mes_destino = (mes_destino - 1) % 12 + 1
    
    ultimo_dia = hoje.replace(
        year=ano_destino,
        month=mes_destino,
        day=calendar.monthrange(ano_destino, mes_destino)[1],
        hour=23,
        minute=59,
        second=59,
        microsecond=999999
    )

    primeiro_dia_api = primeiro_dia.strftime("%Y-%m-%d")
    ultimo_dia_api = ultimo_dia.strftime("%Y-%m-%d")
    resultados = []
    for modo in MODOS_DIARIO:

        if modo == "baixa":
            kwargs = {
                "data_vencimento_inicial": primeiro_dia_api,
                "data_vencimento_final": ultimo_dia_api,
            }

        else:  # insercao
            kwargs = {
                "data_insercao_inicial": primeiro_dia_api,
                "data_insercao_final": ultimo_dia_api,
            }

        resultado = executar_pipeline_financeiro(
            tenant_id=1,
            origem=f"financeiro_diario_{modo}",
            **kwargs,
        )

        resultados.append({
            "modo": modo,
            "resultado": resultado
        })

    return resultados


if __name__ == "__main__":
    print(executar_sances_diario())
