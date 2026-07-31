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

    train_asset_ids = asset_master[asset_master["cmapss_dataset_split"] == "train"]["asset_id"]
    for asset_id in train_asset_ids:
        asset_logs = logs[logs["asset_id"] == asset_id]
        assert (asset_logs["event_type"] == "failure").sum() == 1
        assert (asset_logs["event_type"] == "repair").sum() == 1


def test_test_units_have_no_failure_logs(cmapss_raw_dir):
    datasets = generate_all(cmapss_raw_dir)
    asset_master = datasets["asset_master"]
    logs = datasets["maintenance_logs"]

    test_asset_ids = asset_master[asset_master["cmapss_dataset_split"] == "test"]["asset_id"]
    test_logs = logs[logs["asset_id"].isin(test_asset_ids)]
    assert (test_logs["event_type"] == "failure").sum() == 0


def test_finance_costs_sum_matches_order_total(cmapss_raw_dir):
    datasets = generate_all(cmapss_raw_dir)
    orders = datasets["maintenance_orders"]
    costs = datasets["finance_costs"]

    summed = costs.groupby("order_id")["amount"].sum()
    for _, order in orders.iterrows():
        assert abs(order["total_cost"] - summed[order["order_id"]]) < 0.01
