# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

"""Testes de integração parametrizados do UrlAnalyzer no fluxo híbrido do endpoint /check_url."""

from unittest.mock import AsyncMock
import pytest
from fastapi.testclient import TestClient

from runtime.main import app, combine_risk_scores, classify_risk_score

client = TestClient(app)


@pytest.mark.parametrize(
    "vector_score,url_score,expected",
    [
        (0.0, 0.0, 0.0),
        (0.85, 0.0, 0.85),
        (0.0, 0.80, 0.80),
        (0.50, 0.50, 0.75),
        (0.65, 0.35, 0.7725),
        (0.65, 0.50, 0.825),
        (1.5, 0.5, 1.0),
        (-0.4, 0.25, 0.25),
    ],
)
def test_combine_risk_scores_noisy_or(vector_score, url_score, expected):
    """Valida a combinação probabilística Noisy-OR e saturação em [0.0, 1.0]."""
    assert combine_risk_scores(vector_score, url_score) == expected


@pytest.mark.parametrize(
    "score,expected_status",
    [
        (0.0, "safe"),
        (0.39, "safe"),
        (0.40, "suspicious"),
        (0.74, "suspicious"),
        (0.75, "phishing"),
        (1.0, "phishing"),
    ],
)
def test_classify_risk_score_thresholds(score, expected_status):
    """Valida os limiares de classificação de risco."""
    assert classify_risk_score(score) == expected_status


@pytest.mark.parametrize(
    "critical_url",
    [
        "http://banco@185.20.10.5:8444/login",
        "http://atualize@192.168.100.20:9090//auth/../admin",
        "https://login@xn--banco-seguro-teste-a1b2c3d4.com:9443//verificar",
    ],
)
def test_check_url_fast_block_sem_dom(mock_mongo, critical_url):
    """URLs com múltiplos sinais críticos devem ser bloqueadas no Fast-Path sem pedir DOM."""
    response = client.post("/check_url", json={"url": critical_url})

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "phishing"
    assert data["score"] >= 0.75
    assert data["url_score"] >= 0.75
    assert len(data["reasons"]) >= 2
    mock_mongo.update_one.assert_called_once()


@pytest.mark.parametrize(
    "moderate_url,expected_snippet",
    [
        ("https://xn--80ak6aa92e.com/login", "Punycode"),
        ("http://185.20.10.5/login", "IP"),
        ("https://a.b.c.d.banco.com/auth", "níveis"),
        (f"https://exemplo.com/{'a' * 250}", "comprimento"),
    ],
)
def test_check_url_sinal_leve_sem_dom_pede_conteudo(moderate_url, expected_snippet):
    """URLs com sinais moderados (< 0.75) sem DOM devem solicitar conteúdo e já devolver url_score."""
    response = client.post("/check_url", json={"url": moderate_url})

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "needs_content"
    assert 0.0 < data["url_score"] < 0.75
    assert any(expected_snippet.lower() in r.lower() for r in data["reasons"])


@pytest.mark.parametrize(
    "url,vector_score,expected_status,expected_min_score,expected_reason_snippet",
    [
        ("https://xn--gogle-qoa.com/login", 0.65, "phishing", 0.80, "Punycode"),
        ("https://xn--80ak6aa92e.com/login", 0.65, "phishing", 0.75, "Punycode"),
        ("http://185.20.10.5/login", 0.20, "suspicious", 0.40, "IP"),
        ("https://www.google.com/search?q=ok", 0.50, "suspicious", 0.50, "Similaridade textual"),
        ("https://www.google.com/search?q=ok", 0.85, "phishing", 0.85, "Alta similaridade textual"),
        ("https://www.google.com/search?q=ok", 0.10, "safe", 0.10, ""),
    ],
)
def test_check_url_analise_hibrida_combina_url_e_dom(
    monkeypatch,
    url,
    vector_score,
    expected_status,
    expected_min_score,
    expected_reason_snippet,
):
    """Valida a matriz híbrida Noisy-OR combinando sinais da URL e score vetorial do DOM."""
    monkeypatch.setattr(
        "runtime.main.search_engine.gerar_vetor_consulta_tfidf",
        lambda texto: {"banco": 1.0},
    )
    monkeypatch.setattr(
        "runtime.main.search_engine.ranquear_documentos_completo",
        lambda vetor: [("1", vector_score)],
    )

    response = client.post(
        "/check_url",
        json={"url": url, "dom": "<html><body>Acesse sua conta</body></html>"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == expected_status
    assert data["score"] >= expected_min_score
    if expected_reason_snippet:
        assert any(expected_reason_snippet in r for r in data["reasons"])


@pytest.mark.parametrize(
    "cached_doc,expected_status,expected_score,expected_reasons",
    [
        (
            {"status": "safe", "verificado_sistema": True, "consensus_score": 0},
            "safe",
            0.0,
            [],
        ),
        (
            {
                "status": "phishing",
                "verificado_sistema": True,
                "consensus_score": 0,
                "reasons": ["Uso de IP direto"],
            },
            "phishing",
            0.0,
            ["Uso de IP direto"],
        ),
        (
            {"status": "safe", "verificado_sistema": False, "consensus_score": 15},
            "phishing",
            15.0,
            ["O link utiliza um endereço IP direto em vez de um nome de domínio registrado."],
        ),
        (
            {"status": "safe", "verificado_sistema": False, "consensus_score": -3},
            "safe",
            -3.0,
            [],
        ),
    ],
)
def test_check_url_cache_hits_mongodb(
    mock_mongo, cached_doc, expected_status, expected_score, expected_reasons
):
    """Valida todos os caminhos de Cache HIT do MongoDB preservando retrocompatibilidade e XAI."""
    mock_mongo.find_one = AsyncMock(return_value=cached_doc)

    response = client.post("/check_url", json={"url": "http://185.20.10.5/login"})

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == expected_status
    assert data["score"] == expected_score
    if expected_reasons:
        assert data["reasons"] == expected_reasons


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
