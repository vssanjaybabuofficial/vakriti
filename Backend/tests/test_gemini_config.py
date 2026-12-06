"""The structured-output config must suit both Gemini routes (Vertex vs API key)."""
from app.agents.documents import DocInspection
from app.config import get_settings
from app.gemini import structured_config


def test_vertex_route_uses_pydantic_schema(monkeypatch):
    monkeypatch.setenv("VAKRITI_USE_VERTEX", "true")
    get_settings.cache_clear()
    try:
        cfg = structured_config(DocInspection, None, 0.1)
        assert cfg.response_schema is DocInspection and cfg.response_json_schema is None
    finally:
        get_settings.cache_clear()


def test_api_key_route_uses_json_schema(monkeypatch):
    monkeypatch.setenv("VAKRITI_USE_VERTEX", "false")
    get_settings.cache_clear()
    try:
        cfg = structured_config(DocInspection, "sys", 0.1)
        assert cfg.response_schema is None
        assert cfg.response_json_schema["properties"]["numbers"]["type"] == "object"
        assert cfg.response_mime_type == "application/json"
    finally:
        get_settings.cache_clear()


async def test_structured_turns_a_parsed_dict_into_the_model(monkeypatch):
    """With response_json_schema the SDK parses to a dict; callers expect the pydantic model."""
    from types import SimpleNamespace

    from app import gemini

    class FakeModels:
        async def generate_content(self, **kw):
            return SimpleNamespace(parsed={"doc_type": "ration_card", "holder_name": "Murugesan", "confidence": 0.9}, text=None)

    monkeypatch.setattr(gemini, "client", lambda: SimpleNamespace(aio=SimpleNamespace(models=FakeModels())))
    out = await gemini.structured("m", "x", DocInspection)
    assert isinstance(out, DocInspection) and out.doc_type == "ration_card" and out.holder_name == "Murugesan"
