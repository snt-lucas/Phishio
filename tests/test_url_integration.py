"""Testes de integração do UrlAnalyzer no fluxo híbrido do endpoint /check_url."""

from unittest.mock import AsyncMock
from fastapi.testclient import TestClient

from runtime.main import app, combine_risk_scores, classify_risk_score

client = TestClient(app)


def test_combine_risk_scores_noisy_or():
    """Valida a combinação probabilística Noisy-OR e saturação em [0.0, 1.0]."""
    assert combine_risk_scores(0.0, 0.0) == 0.0
    assert combine_risk_scores(0.85, 0.0) == 0.85
    assert combine_risk_scores(0.0, 0.80) == 0.80
    assert combine_risk_scores(0.50, 0.50) == 0.75
    assert combine_risk_scores(0.65, 0.35) == 0.7725
    assert combine_risk_scores(1.5, 0.5) == 1.0
    assert combine_risk_scores(-0.4, 0.25) == 0.25


def test_classify_risk_score_thresholds():
    """Valida os limiares de classificação de risco."""
    assert classify_risk_score(0.0) == "safe"
    assert classify_risk_score(0.39) == "safe"
    assert classify_risk_score(0.40) == "suspicious"
    assert classify_risk_score(0.74) == "suspicious"
    assert classify_risk_score(0.75) == "phishing"
    assert classify_risk_score(1.0) == "phishing"


def test_check_url_fast_block_sem_dom(mock_mongo):
    """URL com múltiplos sinais críticos deve ser bloqueada no Fast-Path sem pedir DOM."""
    payload = {"url": "http://banco@185.20.10.5:8444/login"}
    response = client.post("/check_url", json=payload)

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "phishing"
    assert data["score"] >= 0.75
    assert data["url_score"] >= 0.75
    assert len(data["reasons"]) >= 3
    mock_mongo.update_one.assert_called_once()


def test_check_url_sinal_leve_sem_dom_pede_conteudo():
    """URL com sinal estrutural moderado (< 0.75) sem DOM deve solicitar conteúdo."""
    payload = {"url": "https://xn--gogle-qoa.com/login"}
    response = client.post("/check_url", json=payload)

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "needs_content"
    assert data["url_score"] == 0.5
    assert any("Punycode" in reason for reason in data["reasons"])


def test_check_url_analise_hibrida_combina_url_e_dom(monkeypatch):
    """Combina score estrutural de URL com score vetorial moderado via Noisy-OR."""
    monkeypatch.setattr(
        "runtime.main.search_engine.gerar_vetor_consulta_tfidf",
        lambda texto: {"banco": 1.0},
    )
    monkeypatch.setattr(
        "runtime.main.search_engine.ranquear_documentos_completo",
        lambda vetor: [("1", 0.65)],
    )

    payload = {
        "url": "https://xn--gogle-qoa.com/login",
        "dom": "<html><body>Acesse sua conta</body></html>",
    }
    response = client.post("/check_url", json=payload)

    assert response.status_code == 200
    data = response.json()
    assert data["url_score"] == 0.5
    assert data["score"] == 0.825
    assert data["status"] == "phishing"
    assert any("Punycode" in reason for reason in data["reasons"])
    assert any("Similaridade textual" in reason for reason in data["reasons"])


def test_check_url_limpa_com_dom_mantem_retrocompatibilidade():
    """URL limpa com DOM preserva contrato retrocompatível e url_score zerado."""
    payload = {
        "url": "https://www.google.com/search?q=phishio",
        "dom": "<html><body>Pesquisa Google</body></html>",
    }
    response = client.post("/check_url", json=payload)

    assert response.status_code == 200
    data = response.json()
    assert data["url_score"] == 0.0
    assert data["status"] in ("safe", "suspicious", "phishing")
    assert isinstance(data["reasons"], list)


def test_check_url_none_nao_quebra(mock_mongo):
    """Payload com url=None não deve causar erro interno 500."""
    mock_mongo.find_one = AsyncMock(return_value=None)
    response = client.post("/check_url", json={"url": None})

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "needs_content"
    assert data["url_score"] == 0.0
