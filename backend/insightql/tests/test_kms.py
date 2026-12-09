"""KMS 替身与凭据解析：引用映射可复现、缺失即 503、口令绝不进 repr。"""

from __future__ import annotations

from pathlib import Path

import pytest

import app.core.kms as kms_module
from app.core.errors import ApiError
from app.core.kms import LocalKms, parse_secret, ref_to_env_key


def test_ref_to_env_key_is_reproducible() -> None:
    assert ref_to_env_key("kms://ds/live_dw_ro") == "KMS_DS_LIVE_DW_RO"
    assert ref_to_env_key("kms://llm/sql-v3") == "KMS_LLM_SQL_V3"


def test_ref_rejects_plain_text_password() -> None:
    with pytest.raises(ApiError) as excinfo:
        ref_to_env_key("dev_live_dw_ro_pwd")
    assert excinfo.value.status_code == 422


def test_parse_secret_supports_user_password_and_json() -> None:
    assert parse_secret("t2sql_ro:dev_pwd").user == "t2sql_ro"
    credential = parse_secret('{"user": "t2sql_ro", "password": "dev_pwd"}')
    assert credential.user == "t2sql_ro"
    assert credential.password == "dev_pwd"


def test_credential_repr_masks_password() -> None:
    credential = parse_secret("t2sql_ro:secret-value")
    assert "secret-value" not in repr(credential)
    assert "***" in repr(credential)


def test_missing_secret_is_503_not_empty_password() -> None:
    kms = LocalKms(environ={})
    with pytest.raises(ApiError) as excinfo:
        kms.resolve("kms://ds/live_dw_ro")
    assert excinfo.value.status_code == 503


def test_resolve_reads_environment_mapping() -> None:
    kms = LocalKms(environ={"KMS_DS_LIVE_DW_RO": "t2sql_ro:dev_pwd"})
    credential = kms.resolve("kms://ds/live_dw_ro")
    assert credential.user == "t2sql_ro"
    assert credential.password == "dev_pwd"


def test_resolve_secret_returns_raw_bearer_token() -> None:
    kms = LocalKms(environ={"KMS_LLM_SQL_V3": "sk-abc123"})
    assert kms.resolve_secret("kms://llm/sql-v3") == "sk-abc123"


def test_resolve_secret_missing_is_503() -> None:
    kms = LocalKms(environ={})
    with pytest.raises(ApiError) as excinfo:
        kms.resolve_secret("kms://llm/sql-v3")
    assert excinfo.value.status_code == 503


def test_resolve_falls_back_to_dotenv_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`cp .env.example .env` 后就能同步，不用每次在 shell 里 export。"""
    (tmp_path / ".env").write_text("KMS_DS_LIVE_DW_RO=t2sql_ro:dev_pwd\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KMS_DS_LIVE_DW_RO", raising=False)
    monkeypatch.setattr(kms_module, "_DOTENV", None)

    credential = LocalKms().resolve("kms://ds/live_dw_ro")

    assert credential.user == "t2sql_ro"
