"""The monthly figure: a real timeline with readable month labels."""

import matplotlib
import pandas as pd

matplotlib.use("Agg")
from matplotlib import pyplot as plt  # noqa: E402

from soba_reference_repo.reports import plotting  # noqa: E402


def frame(months):
    times = [pd.Timestamp(f"{m}-10 12:00") for m in months]
    return pd.DataFrame({"sar_time": times, "product": "P", "satellite": "S1A"})


def test_a_gap_between_two_months_shows_as_empty_months():
    data = frame(["2019-02", "2019-02", "2019-06"])
    table = plotting._monthly_table(data, [True] * 3, "satellite")
    assert [str(m) for m in table.index] == ["2019-02", "2019-03", "2019-04", "2019-05", "2019-06"]
    assert list(table["S1A"]) == [2, 0, 0, 0, 1]


def test_few_months_keep_every_label_and_many_months_are_thinned_out():
    for count, expected in ((6, 6), (120, 18)):
        months = [str(m) for m in pd.period_range("2016-01", periods=count, freq="M")]
        figure, axis = plt.subplots()
        plotting._month_ticks(axis, months)
        assert len(axis.get_xticks()) == expected
        plt.close(figure)


def test_the_monthly_figure_is_written_for_a_ten_year_period(tmp_path):
    data = frame(["2016-02", "2019-04", "2024-07"])
    plotting.figure_monthly(data, tmp_path / "monthly.png")
    assert (tmp_path / "monthly.png").stat().st_size > 5000
