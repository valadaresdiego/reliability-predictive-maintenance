from engineering.synthetic.run_all import generate_all
from engineering.validation.referential_checks import check_referential_integrity


def test_generated_synthetic_data_passes_referential_checks(cmapss_raw_dir):
    datasets = generate_all(cmapss_raw_dir)
    issues = check_referential_integrity(datasets)
    assert issues == [], f"Problemas de integridade encontrados: {issues}"


def test_broken_fk_is_detected(cmapss_raw_dir):
    datasets = generate_all(cmapss_raw_dir)
    broken = datasets.copy()
    broken["maintenance_logs"] = broken["maintenance_logs"].copy()
    broken["maintenance_logs"].loc[0, "asset_id"] = "EQ-DOES-NOT-EXIST"

    issues = check_referential_integrity(broken)
    assert any("maintenance_logs" in issue for issue in issues)
