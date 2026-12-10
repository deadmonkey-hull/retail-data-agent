import pandas as pd

from agent.sanitize import sanitize_result


def test_small_groups_hidden():
    df = pd.DataFrame({"state": ["CA", "NY", "WY"], "user_count": [120, 40, 3]})
    out, notes = sanitize_result(df, min_group_size=5)
    assert list(out["state"]) == ["CA", "NY"]
    assert "fewer than 5" in notes[0]


def test_threshold_is_configurable():
    df = pd.DataFrame({"state": ["CA", "WY"], "n": [120, 8]})
    out, _ = sanitize_result(df, min_group_size=10)
    assert list(out["state"]) == ["CA"]


def test_customers_column():
    df = pd.DataFrame({"age_group": ["18-25", "80+"], "customers": [300, 2]})
    out, _ = sanitize_result(df)
    assert list(out["age_group"]) == ["18-25"]


def test_avg_per_user_not_treated_as_group_size():
    df = pd.DataFrame({"state": ["CA", "NY"], "avg_spend_per_user": [3.2, 80.0]})
    out, _ = sanitize_result(df)
    assert len(out) == 2


def test_revenue_not_treated_as_group_size():
    df = pd.DataFrame({"brand": ["A", "B"], "revenue": [2.5, 1000.0]})
    out, notes = sanitize_result(df)
    assert len(out) == 2 and notes == []


def test_pii_column_dropped():
    df = pd.DataFrame({"email": ["a@b.com"], "total": [10]})
    out, notes = sanitize_result(df)
    assert "email" not in out.columns
    assert notes


def test_email_in_text_masked():
    df = pd.DataFrame({"note": ["contact john.doe@mail.com or +1 555 123 4567"]})
    out, _ = sanitize_result(df)
    assert "john.doe" not in out["note"][0]
    assert "555" not in out["note"][0]
