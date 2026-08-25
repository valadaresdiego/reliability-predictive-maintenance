"""Gera Dados Financeiros de Custos de Manutencao (raw.finance_costs), estilo SAP FI/CO."""

from datetime import date, timedelta

import pandas as pd

from engineering.synthetic.context import SyntheticContext


def generate_finance_costs(maintenance_orders_df: pd.DataFrame, ctx: SyntheticContext) -> pd.DataFrame:
    rng = ctx.rng
    rules = ctx.rules
    lines_min, lines_max = rules["cost_lines_min"], rules["cost_lines_max"]
    cost_category_by_element = rules["cost_category_by_element"]
    cost_elements = ctx.cost_elements["cost_element"].astype(str).tolist()

    rows = []
    counter = 0

    def next_cost_line_id() -> str:
        nonlocal counter
        counter += 1
        return f"FIN-{counter:07d}"

    for _, order in maintenance_orders_df.iterrows():
        n_lines = int(rng.integers(lines_min, lines_max + 1))
        n_lines = min(n_lines, len(cost_elements))
        chosen_elements = rng.choice(cost_elements, size=n_lines, replace=False)

        splits = rng.dirichlet(rng.uniform(0.5, 2.0, size=n_lines))
        amounts = splits * float(order["total_cost"])

        posting_date = date.fromisoformat(order["actual_end"][:10]) + timedelta(days=int(rng.integers(0, 5)))

        # strict=True: ambos tem exatamente n_lines elementos por construcao
        # (rng.choice e rng.dirichlet foram chamados com size=n_lines).
        for element, amount in zip(chosen_elements, amounts, strict=True):
            rows.append(
                {
                    "cost_line_id": next_cost_line_id(),
                    "order_id": order["order_id"],
                    "cost_center": order["cost_center"],
                    "cost_element": element,
                    "cost_category": cost_category_by_element[str(element)],
                    "amount": round(float(amount), 2),
                    "currency": "BRL",
                    "posting_date": posting_date.isoformat(),
                    "fiscal_year": posting_date.year,
                    "fiscal_period": posting_date.month,
                }
            )

    return pd.DataFrame(rows)
