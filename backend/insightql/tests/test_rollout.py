"""灰度分桶与版本选择（P2-05）单元测试。"""

from __future__ import annotations

from app.services.rollout import bucket_of, in_canary, pick_version


def test_bucket_is_stable_and_in_range() -> None:
    for sub in ("sub_1", "sub_2", "sub_10231", "demo_w8"):
        bucket = bucket_of(sub, salt="sql_generate")
        assert 0 <= bucket < 100
        assert bucket_of(sub, salt="sql_generate") == bucket


def test_different_salts_split_differently() -> None:
    subs = [f"sub_{i}" for i in range(50)]
    assert {bucket_of(s, "a") for s in subs} != {bucket_of(s, "b") for s in subs}


def test_zero_and_full_percent_edges() -> None:
    assert in_canary("sub_1", 0) is False
    assert in_canary("sub_1", 100) is True


def test_percent_buckets_are_nested() -> None:
    """5% 命中者必须也在 20% 里，否则灰度扩大时用户会「掉出」实验组。"""
    for i in range(200):
        sub = f"sub_{i}"
        if in_canary(sub, 5):
            assert in_canary(sub, 20)
        if in_canary(sub, 20):
            assert in_canary(sub, 50)


def test_pick_version_falls_back_to_published() -> None:
    versions = [
        {"version": 3, "status": "canary", "canary_percent": 5, "content": "new"},
        {"version": 2, "status": "published", "canary_percent": 0, "content": "old"},
    ]
    # 找一个确定不在 5% 桶里的 sub
    outside = next(
        f"sub_{i}" for i in range(500) if not in_canary(f"sub_{i}", 5, "prompt")
    )
    assert pick_version(versions, outside)["content"] == "old"


def test_pick_version_hits_canary_for_bucket_inside() -> None:
    versions = [
        {"version": 3, "status": "canary", "canary_percent": 100, "content": "new"},
        {"version": 2, "status": "published", "canary_percent": 0, "content": "old"},
    ]
    assert pick_version(versions, "sub_1")["content"] == "new"


def test_pick_version_without_published_returns_none() -> None:
    assert pick_version([{"version": 1, "status": "draft"}], "sub_1") is None
