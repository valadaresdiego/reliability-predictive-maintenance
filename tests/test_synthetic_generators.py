from datetime import date, datetime

import pandas as pd

from engineering.synthetic.context import load_context
from engineering.synthetic.run_all import generate_all


def test_generate_all_is_deterministic(cmapss_raw_dir):
    datasets_1 = generate_all(cmapss_raw_dir, seed=42)
    datasets_2 = generate_all(cmapss_raw_dir, seed=42)

    for key in datasets_1:
        assert datasets_1[key].equals(datasets_2[key]), f"{key} nao e deterministico com a mesma seed"


def test_asset_master_one_per_unit(cmapss_raw_dir):
    datasets = generate_all(cmapss_raw_dir)
    asset_master = datasets["asset_master"]

    assert asset_master["asset_id"].is_unique
    assert (asset_master["cmapss_max_cycle"] > 0).all()


def test_train_units_have_failure_and_repair_logs(cmapss_raw_dir):
    datasets = generate_all(cmapss_raw_dir)
    asset_master = datasets["asset_master"]
    logs = datasets["maintenance_logs"]

    train_assets = asset_master[asset_master["cmapss_dataset_split"] == "train"]
    for _, asset in train_assets.iterrows():
        asset_logs = logs[logs["asset_id"] == asset["asset_id"]]
        expected = int(asset["n_historical_failures"]) + 1
        assert (asset_logs["event_type"] == "failure").sum() == expected
        assert (asset_logs["event_type"] == "repair").sum() == expected


def test_test_units_have_no_current_cycle_failure_logs(cmapss_raw_dir):
    datasets = generate_all(cmapss_raw_dir)
    asset_master = datasets["asset_master"]
    logs = datasets["maintenance_logs"]

    test_assets = asset_master[asset_master["cmapss_dataset_split"] == "test"]
    for _, asset in test_assets.iterrows():
        asset_logs = logs[logs["asset_id"] == asset["asset_id"]]
        current_failures = asset_logs[(asset_logs["event_type"] == "failure") & (asset_logs["is_current_lifecycle"])]
        assert len(current_failures) == 0

        expected_historical = int(asset["n_historical_failures"])
        assert (asset_logs["event_type"] == "failure").sum() == expected_historical


def test_finance_costs_sum_matches_order_total(cmapss_raw_dir):
    datasets = generate_all(cmapss_raw_dir)
    orders = datasets["maintenance_orders"]
    costs = datasets["finance_costs"]

    summed = costs.groupby("order_id")["amount"].sum()
    for _, order in orders.iterrows():
        # Tolerancia cobre o arredondamento por linha (ate 4 linhas de 0.005 cada)
        assert abs(order["total_cost"] - summed[order["order_id"]]) < 0.02


def test_historical_failure_count_matches_criticality_range(cmapss_raw_dir):
    datasets = generate_all(cmapss_raw_dir)
    asset_master = datasets["asset_master"]
    ctx = load_context(seed=42)
    ranges = ctx.rules["historical_failures_by_criticality"]

    for _, asset in asset_master.iterrows():
        low, high = ranges[asset["criticality"]]
        assert low <= asset["n_historical_failures"] <= high


def test_lifecycle_run_lengths_within_configured_range(cmapss_raw_dir):
    datasets = generate_all(cmapss_raw_dir)
    runs = datasets["lifecycle_runs"]
    ctx = load_context(seed=42)
    length_min = ctx.rules["historical_cycle_length_cycles_min"]
    length_max = ctx.rules["historical_cycle_length_cycles_max"]

    historical = runs[~runs["is_current_lifecycle"]]
    assert (historical["run_length_cycles"] >= length_min).all()
    assert (historical["run_length_cycles"] <= length_max).all()


def test_install_date_precedes_current_cycle_start(cmapss_raw_dir):
    datasets = generate_all(cmapss_raw_dir)
    asset_master = datasets["asset_master"]

    for _, asset in asset_master.iterrows():
        install_date = date.fromisoformat(asset["install_date"])
        current_cycle_start = date.fromisoformat(asset["current_cycle_start_date"])
        assert install_date < current_cycle_start


def test_lifecycle_runs_chronologically_ordered_without_overlap(cmapss_raw_dir):
    datasets = generate_all(cmapss_raw_dir)
    runs = datasets["lifecycle_runs"]

    for asset_id, asset_runs in runs.groupby("asset_id"):
        ordered = asset_runs.sort_values("lifecycle_seq")
        seqs = ordered["lifecycle_seq"].tolist()
        assert seqs == list(range(1, len(seqs) + 1)), f"{asset_id}: lifecycle_seq nao e consecutivo"

        previous_end = None
        for _, run in ordered.iterrows():
            run_start = datetime.fromisoformat(run["run_start_date"])
            if previous_end is not None:
                assert previous_end <= run_start, f"{asset_id}: ciclos sobrepostos"
            # `pd.isna`, e nao `is not None`: o ciclo ABERTO (o atual) nao tem data
            # de fim, e o gerador grava None -- mas o pandas escolhe como
            # representar ausencia numa coluna de objeto, e versoes diferentes
            # escolhem diferente. Com pandas 2.3 o None sobrevive; num pandas mais
            # novo ele vira NaN, que NAO e None, e o `fromisoformat` recebia float.
            # Passava aqui e quebrava no CI -- mesma classe do `streamlit>=1.44`
            # resolvendo para uma versao com outro comportamento.
            fim = run["run_end_date"]
            previous_end = run_start if pd.isna(fim) else datetime.fromisoformat(fim)
