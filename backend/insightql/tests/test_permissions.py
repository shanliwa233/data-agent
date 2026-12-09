"""权限点注册表测试：数量、命名、大小写必须与文档口径一致。"""

from app.core.permissions import ALL_PERMISSIONS


def test_eleven_permissions() -> None:
    assert len(ALL_PERMISSIONS) == 11
    assert len(set(ALL_PERMISSIONS)) == 11


def test_permission_naming() -> None:
    for code in ALL_PERMISSIONS:
        assert code == code.lower()
        assert code.startswith("text2sql:")
        assert len(code.split(":")) >= 2
