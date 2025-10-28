from src.llm.providers import make_provider


def test_mock_by_default_without_keys(monkeypatch):
    """Without keys and with 'auto', I expect a Mock provider."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    p = make_provider("auto")
    assert p.name() == "mock"


def test_explicit_mock_preference_even_with_keys(monkeypatch):
    """With 'mock' preference, I expect Mock even if keys are present."""
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "y")

    p = make_provider("mock")
    assert p.name() == "mock"


def test_auto_chooses_both_when_one_key_present(monkeypatch):
    """With one key present, 'auto' should enable comparison provider ('both')."""
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    p = make_provider("auto")
    assert p.name() == "both"


def test_both_falls_back_to_mock_when_no_keys(monkeypatch):
    """If 'both' is requested but no keys exist, selection should fall back to Mock."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    p = make_provider("both")
    assert p.name() == "mock"
