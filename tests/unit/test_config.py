import pytest
from pydantic import ValidationError

from incident_system.config import Settings, get_settings


def test_settings_defaults_to_mock_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_MODE", raising=False)
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.llm_mode == "mock"
    assert settings.max_verification_attempts == 2


def test_claude_mode_requires_key() -> None:
    with pytest.raises(ValidationError):
        Settings(llm_mode="claude", anthropic_api_key=None)
