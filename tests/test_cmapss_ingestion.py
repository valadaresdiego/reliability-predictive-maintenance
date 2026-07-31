from engineering.ingestion.cmapss.extract import CYCLE_COLUMNS, read_cycles_file, read_rul_file
from engineering.ingestion.cmapss.transform import combine_cycles, enforce_dtypes, max_cycle_per_unit


def test_read_cycles_file_has_expected_columns(cmapss_raw_dir):
    df = read_cycles_file(cmapss_raw_dir / "train_FD004.txt", "train")
    assert list(df.columns[: len(CYCLE_COLUMNS)]) == CYCLE_COLUMNS
    assert (df["dataset_split"] == "train").all()
    assert len(df) > 0


def test_read_cycles_file_missing_raises(tmp_path):
    try:
        read_cycles_file(tmp_path / "does_not_exist.txt", "train")
        assert False, "esperava FileNotFoundError"
    except FileNotFoundError:
        pass


def test_read_rul_file_aligned_with_test_units(cmapss_raw_dir):
    test_df = enforce_dtypes(read_cycles_file(cmapss_raw_dir / "test_FD004.txt", "test"))
    rul_df = read_rul_file(cmapss_raw_dir / "RUL_FD004.txt")
    assert set(rul_df["unit_number"]) == set(test_df["unit_number"].unique())


def test_combine_and_max_cycle(cmapss_raw_dir):
    train = enforce_dtypes(read_cycles_file(cmapss_raw_dir / "train_FD004.txt", "train"))
    test = enforce_dtypes(read_cycles_file(cmapss_raw_dir / "test_FD004.txt", "test"))
    cycles = combine_cycles(train, test)

    assert len(cycles) == len(train) + len(test)

    max_train = max_cycle_per_unit(cycles, "train")
    for _, row in max_train.iterrows():
        expected = train[train["unit_number"] == row["unit_number"]]["time_in_cycles"].max()
        assert row["max_cycle"] == expected
