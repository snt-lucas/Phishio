# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

from pathlib import Path
import zipfile
import pytest
from fastapi.testclient import TestClient

from runtime.core.Security import mask_mongo_uri
from runtime.main import app
from scripts.generate_extension_config import (
    generate_config_file,
    parse_env_file,
    validate_prod_env,
)
from scripts.package_extension import compute_sha256, package_extension, verify_package

client = TestClient(app)


def test_sql_nosql_injection():
    payload = {
        "url": "http://example.com/login?user={'$gt': ''}",
        "dom": "<html> test injection </html>",
    }
    response = client.post("/check_url", json=payload)
    assert response.status_code in [
        200,
        422,
    ], "O sistema não deve quebrar (500) com caracteres de escape."


def test_payload_ddos_dom():
    large_dom = "A" * 5 * 1024 * 1024
    payload = {
        "url": "http://example.com/huge",
        "dom": large_dom,
    }
    response = client.post("/check_url", json=payload)
    assert response.status_code in (
        413,
        422,
    ), "Payloads acima do limite devem ser bloqueados com 413/422 sem erro 500."


def test_malformed_url():
    payload = {
        "url": "javascript:alert(1)",
        "dom": "<html>xss</html>",
    }
    response = client.post("/check_url", json=payload)
    assert (
        response.status_code != 500
    ), "URLs malformadas ou com protocolos perigosos não devem causar falha interna."


def test_headers_exposure():
    response = client.get("/openapi.json")
    headers = response.headers

    assert "x-powered-by" not in headers.keys()
    assert "server" not in headers.keys() or headers["server"] != "uvicorn"
    assert headers.get("x-content-type-options") == "nosniff"
    assert headers.get("x-frame-options") == "DENY"
    assert headers.get("referrer-policy") == "no-referrer"
    assert headers.get("cache-control") == "no-store"
    assert headers.get("x-robots-tag") == "noindex, nofollow, noarchive"


def test_robots_txt_blocks_indexing():
    response = client.get("/robots.txt")
    assert response.status_code == 200
    assert response.headers.get("content-type", "").startswith("text/plain")
    assert response.headers.get("x-robots-tag") == "noindex, nofollow, noarchive"
    assert "User-agent: *" in response.text
    assert "Disallow: /" in response.text


@pytest.mark.parametrize(
    ("endpoint", "payload"),
    [
        ("/check_url", {"url": "https://example.com"}),
        ("/reportar_url", {"url": "https://example.com", "voto": 1}),
        ("/registrar_consentimento", {"versao_termos": "v1.0", "user_agent": "TestUA"}),
    ],
)
def test_api_key_enforcement(monkeypatch, endpoint, payload):
    monkeypatch.setenv("PHISHIO_API_KEY", "segredo-forte-teste-123")

    res_missing = client.post(endpoint, json=payload)
    assert res_missing.status_code == 401

    res_wrong = client.post(
        endpoint, json=payload, headers={"X-API-Key": "chave-errada"}
    )
    assert res_wrong.status_code == 401

    res_ok = client.post(
        endpoint, json=payload, headers={"X-API-Key": "segredo-forte-teste-123"}
    )
    assert res_ok.status_code == 200

    res_health = client.get("/")
    assert res_health.status_code == 200


def test_production_fail_closed_when_secrets_missing(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("PHISHIO_API_KEY", raising=False)
    monkeypatch.delenv("LGPD_IP_SALT", raising=False)

    res_no_key = client.post("/check_url", json={"url": "https://example.com"})
    assert res_no_key.status_code == 503

    monkeypatch.setenv("PHISHIO_API_KEY", "prod-test-key")
    res_no_salt = client.post(
        "/registrar_consentimento",
        json={"versao_termos": "v1.0", "user_agent": "TestUA"},
        headers={"X-API-Key": "prod-test-key"},
    )
    assert res_no_salt.status_code == 503


def test_rate_limiting_returns_429_with_retry_after(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_REPORT_URL", "2")
    payload = {"url": "https://example.com/phish", "voto": 1}

    assert client.post("/reportar_url", json=payload).status_code == 200
    assert client.post("/reportar_url", json=payload).status_code == 200

    blocked = client.post("/reportar_url", json=payload)
    assert blocked.status_code == 429
    assert int(blocked.headers.get("retry-after", "0")) >= 1


@pytest.mark.parametrize(
    ("raw_uri", "expected_uri"),
    [
        (
            "mongodb://admin:s3cr3t@mongo:27017/phishio_prod",
            "mongodb://***:***@mongo:27017/phishio_prod",
        ),
        (
            "mongodb+srv://user:p%40ss@cluster.example.net/db?retryWrites=true",
            "mongodb+srv://***:***@cluster.example.net/db?retryWrites=true",
        ),
        (
            "mongodb://localhost:27017/phishio_dev",
            "mongodb://localhost:27017/phishio_dev",
        ),
    ],
)
def test_mask_mongo_uri_redacts_credentials(raw_uri, expected_uri):
    assert mask_mongo_uri(raw_uri) == expected_uri


def test_generate_extension_config_from_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("PHISHIO_API_ENDPOINT", raising=False)
    monkeypatch.delenv("PHISHIO_API_KEY", raising=False)

    env_file = tmp_path / ".env.prod"
    env_file.write_text(
        'PHISHIO_API_ENDPOINT="https://api.example.test/"\n'
        "PHISHIO_API_KEY=chave-gerada-abc\n",
        encoding="utf-8",
    )
    output_js = tmp_path / "config.local.js"

    generated = generate_config_file(env_file, output_js)
    content = generated.read_text(encoding="utf-8")

    assert 'API_ENDPOINT: "https://api.example.test"' in content
    assert 'API_KEY: "chave-gerada-abc"' in content

    monkeypatch.setenv("PHISHIO_API_ENDPOINT", "https://override.example.test/")
    generated_override = generate_config_file(env_file, output_js)
    override_content = generated_override.read_text(encoding="utf-8")
    assert 'API_ENDPOINT: "https://override.example.test"' in override_content


def test_parse_env_file_handles_crlf_quotes_and_special_chars(tmp_path):
    env_file = tmp_path / ".env.prod"
    env_file.write_bytes(
        b"# comentario\r\n"
        b'MONGO_URI="mongodb://user:a#b=c@mongo-prod:27017/phishio_prod?authSource=admin"\r\n'
        b"PHISHIO_API_KEY='chave=com#simbolos\"especiais'\r\n"
        b"LGPD_IP_SALT=salt_simples_123\r\n"
    )

    parsed = parse_env_file(env_file)
    assert (
        parsed["MONGO_URI"]
        == "mongodb://user:a#b=c@mongo-prod:27017/phishio_prod?authSource=admin"
    )
    assert parsed["PHISHIO_API_KEY"] == 'chave=com#simbolos"especiais'
    assert parsed["LGPD_IP_SALT"] == "salt_simples_123"


def test_generate_and_validate_reject_placeholders(tmp_path, monkeypatch):
    monkeypatch.delenv("PHISHIO_API_ENDPOINT", raising=False)
    monkeypatch.delenv("PHISHIO_API_KEY", raising=False)

    env_file = tmp_path / ".env.prod"
    env_file.write_text(
        "MONGO_URI=mongodb://mongo-prod:27017/phishio_prod\n"
        "PHISHIO_API_KEY=<GERE_UMA_CHAVE_FORTE_HEX_64_CHARS>\n"
        "LGPD_IP_SALT=salt_real_ok\n"
        "PHISHIO_API_ENDPOINT=https://<SEU-HOST>.<SUA-TAILNET>.ts.net\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="placeholder"):
        generate_config_file(env_file, tmp_path / "config.local.js")

    with pytest.raises(ValueError, match="PHISHIO_API_KEY"):
        validate_prod_env(env_file)


def test_validate_prod_env_reports_endpoint_presence(tmp_path):
    env_no_ep = tmp_path / ".env.noep"
    env_no_ep.write_text(
        "MONGO_URI=mongodb://mongo-prod:27017/phishio_prod\n"
        "PHISHIO_API_KEY=chave_real_ok\n"
        "LGPD_IP_SALT=salt_real_ok\n",
        encoding="utf-8",
    )
    assert validate_prod_env(env_no_ep) == {"has_endpoint": False}

    env_with_ep = tmp_path / ".env.withep"
    env_with_ep.write_text(
        "MONGO_URI=mongodb://mongo-prod:27017/phishio_prod\n"
        "PHISHIO_API_KEY=chave_real_ok\n"
        "LGPD_IP_SALT=salt_real_ok\n"
        "PHISHIO_API_ENDPOINT=https://api.example.test\n",
        encoding="utf-8",
    )
    assert validate_prod_env(env_with_ep) == {"has_endpoint": True}


def test_package_extension_builds_valid_zip_without_local_secrets(tmp_path):
    ext_dir = Path(__file__).resolve().parent.parent / "extension"
    output_zip = tmp_path / "phishio-extension-v1.0.0-beta.1.zip"

    zip_path, sha_path = package_extension(ext_dir, output_zip)
    assert zip_path.exists()
    assert sha_path.exists()

    expected_sha = compute_sha256(zip_path)
    assert sha_path.read_text(encoding="utf-8").strip() == f"{expected_sha}  {zip_path.name}"

    with zipfile.ZipFile(zip_path, "r") as zf:
        assert zf.testzip() is None
        names = set(zf.namelist())
        assert "manifest.json" in names
        assert "config.js" in names
        assert "config.local.js" not in names


def test_verify_package_rejects_secret_leak_in_zip(tmp_path):
    ext_dir = Path(__file__).resolve().parent.parent / "extension"
    base_zip, _ = package_extension(ext_dir, tmp_path / "base.zip")

    leaked_cfg_zip = tmp_path / "leaked_cfg.zip"
    with zipfile.ZipFile(base_zip, "r") as src, zipfile.ZipFile(leaked_cfg_zip, "w") as dst:
        for item in src.infolist():
            dst.writestr(item, src.read(item.filename))
        dst.writestr("config.local.js", "globalThis.PhishioLocalConfig = {};")

    with pytest.raises(ValueError, match="config.local.js"):
        verify_package(leaked_cfg_zip)

    leaked_host_zip = tmp_path / "leaked_host.zip"
    with zipfile.ZipFile(base_zip, "r") as src, zipfile.ZipFile(leaked_host_zip, "w") as dst:
        for item in src.infolist():
            dst.writestr(item, src.read(item.filename))
        dst.writestr("extra.js", 'const url = "https://myhost.tailfake1.ts.net/";')

    with pytest.raises(ValueError, match="Tailscale"):
        verify_package(leaked_host_zip)
