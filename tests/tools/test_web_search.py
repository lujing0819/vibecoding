from urllib.error import HTTPError

from cdex.config import SearchConfig
from cdex.tools.web_search import DeepSeekSearchClient, WebSearchInput, create_web_search_tool


def test_deepseek_search_maps_citations():
    def fake_transport(url, payload, headers, timeout):
        assert url == "https://api.deepseek.com/v1/tools/search"
        assert payload["query"] == "Python 3.14"
        assert headers["Authorization"] == "Bearer key"
        return {
            "results": [{
                "title": "Python",
                "url": "https://python.org/",
                "snippet": "release",
                "summary": "release notes",
                "content": "",
                "date": None,
                "site_name": "Python",
                "authority": 4,
                "rerank_score": 2.8,
            }]
        }

    client = DeepSeekSearchClient(SearchConfig(api_key="key"), fake_transport)
    response = client.search(WebSearchInput(query="Python 3.14"))

    assert response["status"] == "ok"
    assert response["detail"]["results"][0]["citation"] == "https://python.org/"


def test_search_without_key_is_unavailable():
    client = DeepSeekSearchClient(SearchConfig())

    response = client.search(WebSearchInput(query="test"))

    assert response["status"] == "unavailable"
    assert response["reason"] == "deepseek_search_not_configured"


def test_search_reports_authentication_failure():
    def fake_transport(url, payload, headers, timeout):
        raise HTTPError(url, 401, "Authorization Required", {}, None)

    client = DeepSeekSearchClient(SearchConfig(api_key="invalid"), fake_transport)

    response = client.search(WebSearchInput(query="北京天气"))

    assert response["status"] == "unavailable"
    assert response["reason"] == "deepseek_search_auth_failed"
    assert response["detail"]["http_status"] == 401


def test_web_search_input_schema_has_limits():
    schema = create_web_search_tool(DeepSeekSearchClient(SearchConfig())).args_schema.model_json_schema()

    assert schema["properties"]["count"]["maximum"] == 50
    assert schema["additionalProperties"] is False

