# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

"""Módulo principal da API FastAPI para detecção híbrida de phishing (MongoDB + Analisador de URL + Motor Vetorial SQLite)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import asyncio
import hashlib
import logging
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Optional

from pydantic import BaseModel, Field
from fastapi.middleware.cors import CORSMiddleware
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from motor.motor_asyncio import AsyncIOMotorClient

from core.GeoLocator import get_location_by_ip
from core.SearchEngine import SearchEngine
from core.Security import (
    InMemoryRateLimiter,
    RequestSizeLimitMiddleware,
    SecurityHeadersMiddleware,
    get_allowed_origin_regex,
    get_allowed_origins,
    get_lgpd_salt,
    get_trusted_proxies,
    is_production_env,
    mask_mongo_uri,
    verify_api_key,
)
from core.UrlAnalyzer import default_url_analyzer

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("PhishioAPI")
logging.getLogger("urllib3.connectionpool").setLevel(logging.ERROR)

IS_PRODUCTION = is_production_env()
EXPOSE_DOCS = (
    os.getenv("EXPOSE_DOCS", "false" if IS_PRODUCTION else "true").strip().lower()
    == "true"
)
TRUSTED_PROXIES = get_trusted_proxies()

URL_FAST_BLOCK_THRESHOLD = 0.75
PHISHING_THRESHOLD = 0.75
SUSPICIOUS_THRESHOLD = 0.40

logger.info("Iniciando o carregamento prévio do Motor Vetorial")
search_engine = SearchEngine()

app = FastAPI(
    title="Phishio API",
    description="API para detecção híbrida de phishing (MongoDB Cache + Analisador de URL + Motor Vetorial SQLite).",
    version="1.0.0",
    docs_url="/docs" if EXPOSE_DOCS else None,
    redoc_url="/redoc" if EXPOSE_DOCS else None,
    openapi_url="/openapi.json" if EXPOSE_DOCS else None,
)

ALLOWED_ORIGINS = get_allowed_origins()
ALLOWED_ORIGIN_REGEX = get_allowed_origin_regex()

app.add_middleware(RequestSizeLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=ALLOWED_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key"],
)
app.add_middleware(SecurityHeadersMiddleware)

rate_limiter = InMemoryRateLimiter()

# Inicialização assíncrona do MongoDB
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/phishio_dev")
try:
    mongo_client = AsyncIOMotorClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    db = mongo_client.get_default_database()
    if db is None or db.name in ("admin", "test", "local"):
        env_name = os.getenv("ENVIRONMENT", "development").lower()
        default_db = "phishio_prod" if "prod" in env_name else "phishio_dev"
        db = mongo_client[default_db]

    col_reputacao = db["reputacao_urls_v2"]
    col_reports = db["reports_geolocalizados"]
    col_consent = db["user_consent"]
    logger.info(
        f"Conexão com MongoDB inicializada com sucesso em: {mask_mongo_uri(MONGO_URI)} (Database: {db.name})"
    )
except Exception as e:
    logger.critical(f"Falha ao inicializar o cliente MongoDB: {e}")
    mongo_client = None
    db = None
    col_reputacao = None
    col_reports = None
    col_consent = None


class CheckUrlRequest(BaseModel):
    """Payload esperado para a verificação de URL."""

    url: Optional[str] = Field(
        ..., max_length=4096, description="A URL completa da página a ser analisada."
    )
    dom: Optional[str] = Field(
        default="",
        max_length=512_000,
        description="O conteúdo textual (DOM) da página.",
    )
    content: Optional[str] = Field(
        default="",
        max_length=256_000,
        description="O conteúdo de texto extraído da página (innerText).",
    )


class CheckUrlResponse(BaseModel):
    """Resposta da análise da URL."""

    status: str = Field(
        ...,
        description="O veredito da análise: 'safe', 'suspicious', 'phishing', ou 'needs_content'.",
    )
    score: float = Field(..., description="O score de confiança do veredito.")
    url_score: float = Field(
        default=0.0,
        description="Score de risco estrutural calculado exclusivamente sobre os sinais da URL [0.0, 1.0].",
    )
    reasons: list[str] = Field(
        default_factory=list,
        description="Explicações estruturadas dos fatores de risco detectados (XAI).",
    )


class ReportRequest(BaseModel):
    """Payload esperado para o reporte de uma URL pelo usuário."""

    url: str = Field(
        ..., max_length=4096, description="A URL da página que está sendo reportada."
    )
    voto: int = Field(
        ...,
        description="O voto do usuário: 1 para phishing, -1 para seguro.",
        ge=-1,
        le=1,
    )


class ReportResponse(BaseModel):
    """Resposta do reporte de URL."""

    message: str = Field(..., description="Mensagem de confirmação do reporte.")
    new_status: str = Field(
        ..., description="O novo status operacional da URL após o reporte."
    )
    new_score: float = Field(..., description="O novo score de consenso da URL.")


class ConsentRequest(BaseModel):
    """Payload esperado para registrar o consentimento do usuário."""

    versao_termos: str = Field(
        ..., max_length=32, description="A versão dos termos aceitos."
    )
    user_agent: Optional[str] = Field(
        default="Desconhecido",
        max_length=512,
        description="O User-Agent do navegador.",
    )


def enforce_rate_limit(
    bucket: str, env_var: str, default_limit: int, window_seconds: int = 60
):
    """Fábrica de dependência FastAPI para controle de taxa por IP e rota."""

    def _dependency(request: Request) -> None:
        raw_limit = os.getenv(env_var, str(default_limit)).strip()
        try:
            limit = int(raw_limit)
        except ValueError:
            limit = default_limit

        client_ip = get_secure_client_ip(request)
        allowed, retry_after = rate_limiter.check(bucket, client_ip, limit, window_seconds)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Limite de requisições excedido. Tente novamente em instantes.",
                headers={"Retry-After": str(retry_after)},
            )

    return _dependency


def generate_doc_id(url: str) -> str:
    """
    Normaliza a URL para garantir Cache HIT independente de protocolo ou subdomínio 'www'.
    Seguindo a lógica de desduplicação da Seção 3.1 do TCC.
    """
    u = url.lower().strip()
    u = u.replace("https://", "").replace("http://", "").replace("www.", "")
    u = u.split("?")[0].split("#")[0]
    u = u.rstrip("/")
    return hashlib.sha256(u.encode("utf-8")).hexdigest()


async def log_vote_audit(url_id: str, voto: int, novo_status: str):
    """Função utilitária assíncrona para registrar o log de auditoria de votos."""
    timestamp = datetime.now(ZoneInfo("America/Sao_Paulo")).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    log_entry = f"{timestamp} | [SUCCESS] Incremento Concluído | ID: {url_id} | Voto: {voto} | Novo Status: {novo_status}\n"

    def write_log():
        with open("audit_votes.log", "a", encoding="utf-8") as f:
            f.write(log_entry)

    await asyncio.to_thread(write_log)


def get_secure_client_ip(request: Request) -> str:
    """Extrai o IP real do cliente validando proxies confiáveis e evita IP Spoofing."""
    remote_addr = request.client.host if request.client else "IP_Desconhecido"
    forwarded_for = request.headers.get("x-forwarded-for")
    real_ip = request.headers.get("x-real-ip")

    if forwarded_for or real_ip:
        if remote_addr in TRUSTED_PROXIES:
            if forwarded_for:
                return forwarded_for.split(",")[0].strip()
            return real_ip.strip()
        else:
            logger.warning(
                f"[AUDITORIA] Tentativa de IP Spoofing bloqueada! Remetente não confiável ({remote_addr}) enviou cabeçalhos de proxy."
            )

    return remote_addr


@app.get("/")
async def root():
    """Rota raiz com status do serviço e diagnóstico rápido."""
    return {
        "app": "Phishio API",
        "status": "online",
        "version": "1.0.0",
        "database": "mongodb",
        "database_connected": col_reputacao is not None,
    }


@app.get("/robots.txt", response_class=PlainTextResponse, include_in_schema=False)
async def robots_txt():
    """Instrui buscadores e crawlers a não indexarem o domínio da API."""
    return "User-agent: *\nDisallow: /\n"


@app.get("/extension")
async def redirecionar_avaliadores():
    """Rota para redirecionar a banca de avaliadores do TCC para a Landing Page no GitHub Pages."""
    logger.info("[TCC] Avaliador acessou o site da extensão. Redirecionando para o GitHub Pages.")
    return RedirectResponse(
        url="https://pedroluckeroth.github.io/Site-Phishio-TCC-Extension/",
        status_code=301,
    )


def combine_risk_scores(vector_score: float, url_score: float) -> float:
    """Combina o score vetorial (TF-IDF) e o score estrutural de URL via Noisy-OR."""
    v = max(0.0, min(1.0, float(vector_score)))
    u = max(0.0, min(1.0, float(url_score)))
    return round(min(1.0, v + u - (v * u)), 4)


def classify_risk_score(score: float) -> str:
    """Classifica o score final em 'phishing', 'suspicious' ou 'safe'."""
    if score >= PHISHING_THRESHOLD:
        return "phishing"
    if score >= SUSPICIOUS_THRESHOLD:
        return "suspicious"
    return "safe"


@app.post(
    "/check_url",
    response_model=CheckUrlResponse,
    dependencies=[
        Depends(verify_api_key),
        Depends(enforce_rate_limit("check_url", "RATE_LIMIT_CHECK_URL", 60)),
    ],
)
async def check_url(request: CheckUrlRequest):
    """Verifica o status de segurança de uma URL combinando Cache MongoDB, UrlAnalyzer e Motor Vetorial."""
    raw_url = request.url or ""
    doc_id = generate_doc_id(raw_url)

    # Análise estrutural síncrona (< 1ms, sem I/O)
    url_analysis = default_url_analyzer.analyze(raw_url)
    url_score = url_analysis.risk_score
    url_reasons = list(url_analysis.reasons)

    # 1. Consulta em Cache (MongoDB)
    if col_reputacao is not None:
        try:
            logger.debug(f"[MONGO] Buscando ID: {doc_id} para URL: {raw_url}")
            doc = await col_reputacao.find_one({"_id": doc_id})

            if doc:
                score = float(doc.get("consensus_score", 0))
                is_verified = doc.get("verificado_sistema", False)
                status_banco = doc.get("status", "safe")

                logger.debug(f"[MONGO] Documento em Cache! Status: {status_banco}, Score: {score}")

                if is_verified:
                    logger.info(f"[CACHE HIT] Status: {status_banco} (Autoridade) | Score: {score} | URL: {raw_url}")
                    cached_reasons = doc.get("reasons", []) if status_banco == "safe" else (doc.get("reasons") or url_reasons)
                    return CheckUrlResponse(
                        status=status_banco,
                        score=score,
                        url_score=url_score,
                        reasons=cached_reasons,
                    )

                if score >= 15:
                    logger.info(f"[CACHE HIT] Status: phishing (Comunidade) | Score: {score} | URL: {raw_url}")
                    return CheckUrlResponse(
                        status="phishing",
                        score=score,
                        url_score=url_score,
                        reasons=doc.get("reasons") or url_reasons,
                    )

                if score < 0:
                    logger.info(f"[CACHE HIT] Status: safe (Comunidade) | Score: {score} | URL: {raw_url}")
                    return CheckUrlResponse(
                        status="safe",
                        score=score,
                        url_score=url_score,
                        reasons=doc.get("reasons", []),
                    )

                logger.info(f"[CACHE NEUTRAL] Score: {score}. Acionando análise profunda para URL: {raw_url}")
            else:
                logger.info(f"[CACHE MISS] ID: {doc_id} ausente no MongoDB. URL: {raw_url}")
        except Exception as e:
            logger.error(f"Erro na consulta de cache MongoDB para {raw_url}: {e}")

    # 2. Fast-Path Estrutural: se DOM não foi fornecido, bloqueia imediatamente se URL for crítica
    if not request.dom or request.dom.strip() == "":
        if url_analysis.is_valid and url_score >= URL_FAST_BLOCK_THRESHOLD:
            logger.info(f"[URL FAST-BLOCK] Score URL: {url_score:.4f} | Motivos: {len(url_reasons)} | URL: {raw_url}")
            if col_reputacao is not None:
                try:
                    now = datetime.now(ZoneInfo("America/Sao_Paulo"))
                    await col_reputacao.update_one(
                        {"_id": doc_id},
                        {
                            "$set": {
                                "url": raw_url,
                                "status": "phishing",
                                "consensus_score": 0,
                                "verificado_sistema": True,
                                "score_vetorial": 0.0,
                                "score_url": url_score,
                                "score_final": url_score,
                                "reasons": url_reasons,
                                "detection_source": "url_analyzer",
                                "last_updated": now,
                            }
                        },
                        upsert=True,
                    )
                except Exception as cache_err:
                    logger.error(f"Erro ao salvar cache MongoDB no fast-block para {raw_url}: {cache_err}")

            return CheckUrlResponse(
                status="phishing",
                score=url_score,
                url_score=url_score,
                reasons=url_reasons,
            )

        logger.info(f"[CONTENT NEEDED] DOM não fornecido. Solicitando à extensão para URL: {raw_url}")
        return CheckUrlResponse(
            status="needs_content",
            score=url_score,
            url_score=url_score,
            reasons=url_reasons,
        )

    # 3. Análise Híbrida (Motor Vetorial SQLite / TF-IDF + Sinais Estruturais de URL)
    logger.info(f"[VECTOR ENGINE] Acionando análise híbrida de conteúdo para URL: {raw_url}")
    try:
        texto_base = request.content if request.content else request.dom

        vetor_query = await asyncio.to_thread(search_engine.gerar_vetor_consulta_tfidf, texto_base)
        resultados = await asyncio.to_thread(search_engine.ranquear_documentos_completo, vetor_query)

        vector_score = float(resultados[0][1]) if resultados else 0.0
        score_final = combine_risk_scores(vector_score, url_score)
        status_final = classify_risk_score(score_final)

        reasons = list(url_reasons)
        if vector_score >= PHISHING_THRESHOLD:
            reasons.append(f"Alta similaridade textual com páginas de phishing conhecidas (score vetorial: {vector_score:.2f}).")
        elif vector_score >= SUSPICIOUS_THRESHOLD:
            reasons.append(f"Similaridade textual moderada com padrões suspeitos (score vetorial: {vector_score:.2f}).")

        logger.info(
            f"[HYBRID RESULT] Status: {status_final} | Final: {score_final:.4f} "
            f"(Vetorial: {vector_score:.4f}, URL: {url_score:.4f}) | URL: {raw_url}"
        )

        if col_reputacao is not None and (resultados or status_final != "safe"):
            try:
                if resultados and url_score > 0:
                    detection_source = "hybrid"
                elif resultados:
                    detection_source = "vector_engine"
                else:
                    detection_source = "url_analyzer"

                now = datetime.now(ZoneInfo("America/Sao_Paulo"))
                await col_reputacao.update_one(
                    {"_id": doc_id},
                    {
                        "$set": {
                            "url": raw_url,
                            "status": status_final,
                            "consensus_score": 0,
                            "verificado_sistema": True,
                            "score_vetorial": vector_score,
                            "score_url": url_score,
                            "score_final": score_final,
                            "reasons": reasons,
                            "detection_source": detection_source,
                            "last_updated": now,
                        }
                    },
                    upsert=True,
                )
            except Exception as cache_err:
                logger.error(f"Erro ao salvar cache MongoDB para {raw_url}: {cache_err}")

        return CheckUrlResponse(
            status=status_final,
            score=score_final,
            url_score=url_score,
            reasons=reasons,
        )

    except Exception as e:
        logger.error(f"Erro crítico no motor vetorial: {e}")
        raise HTTPException(status_code=500, detail="Erro interno durante a análise de conteúdo.")


@app.post(
    "/reportar_url",
    dependencies=[
        Depends(verify_api_key),
        Depends(enforce_rate_limit("reportar_url", "RATE_LIMIT_REPORT_URL", 10)),
    ],
)
async def reportar_url(request: Request, dados: ReportRequest):
    """
    Unifica Indicador 1 (Colaboração) e Indicador 2 (Confiabilidade).
    Captura IP, localiza geograficamente e atualiza o score de consenso no MongoDB.
    """
    if col_reputacao is None or col_reports is None:
        raise HTTPException(status_code=503, detail="Banco de dados MongoDB indisponível.")

    url_id = generate_doc_id(dados.url)
    client_ip = get_secure_client_ip(request)
    geo_data = get_location_by_ip(client_ip)
    now = datetime.now(ZoneInfo("America/Sao_Paulo"))

    try:
        # Inserção do relatório geolocalizado
        await col_reports.insert_one(
            {
                "url": dados.url,
                "ip": client_ip,
                "estado": geo_data.get("estado", "Desconhecido"),
                "cidade": geo_data.get("cidade", "Desconhecido"),
                "pais": geo_data.get("pais", "Desconhecido"),
                "voto": dados.voto,
                "timestamp": now,
            }
        )

        voto_p = 1 if dados.voto == 1 else 0
        voto_s = 1 if dados.voto == -1 else 0

        # Atualização atômica de contadores e consenso
        await col_reputacao.update_one(
            {"_id": url_id},
            {
                "$set": {"url": dados.url, "last_updated": now},
                "$inc": {
                    "total_votos": 1,
                    "votos_phishing": voto_p,
                    "votos_seguro": voto_s,
                    "consensus_score": dados.voto,
                },
            },
            upsert=True,
        )

        doc = await col_reputacao.find_one({"_id": url_id})
        if doc:
            score = doc.get("consensus_score", 0)
            status_atual = doc.get("status", "safe")
            novo_status = status_atual

            if score >= 15:
                novo_status = "phishing"
                await col_reputacao.update_one({"_id": url_id}, {"$set": {"status": novo_status}})
            elif score < 0:
                novo_status = "safe"
                await col_reputacao.update_one({"_id": url_id}, {"$set": {"status": novo_status}})

            await log_vote_audit(url_id, dados.voto, novo_status)

        logger.info(f"Reporte Completo: {dados.url} | IP: {client_ip} | Voto: {dados.voto}")
        return {
            "success": True,
            "message": "Reporte e geolocalização processados com sucesso no MongoDB.",
        }

    except Exception as e:
        logger.error(f"Erro no processamento unificado MongoDB: {e}")
        raise HTTPException(status_code=500, detail="Erro interno ao processar colaboração.")


@app.post(
    "/registrar_consentimento",
    dependencies=[
        Depends(verify_api_key),
        Depends(enforce_rate_limit("registrar_consentimento", "RATE_LIMIT_CONSENT", 10)),
    ],
)
async def registrar_consentimento(request: Request, dados: ConsentRequest):
    """
    Registra o aceite dos termos de uso da extensão (LGPD).
    Usa um hash do IP para fins de auditoria anônima no MongoDB.
    """
    if col_consent is None:
        raise HTTPException(status_code=503, detail="Banco de dados MongoDB indisponível.")

    client_ip = get_secure_client_ip(request)
    lgpd_salt = get_lgpd_salt()
    ip_hash = hashlib.sha256((client_ip + lgpd_salt).encode("utf-8")).hexdigest()
    now = datetime.now(ZoneInfo("America/Sao_Paulo"))

    try:
        await col_consent.update_one(
            {"_id": ip_hash},
            {
                "$set": {
                    "ip_hash": ip_hash,
                    "consent": True,
                    "versao_termo": dados.versao_termos,
                    "user_agent": dados.user_agent,
                    "data_aceite": now,
                    "ultimo_ip_mascarado": f"{client_ip.split('.')[0]}.*.*.*",
                }
            },
            upsert=True,
        )

        logger.info(f"Consentimento registrado no MongoDB para IP (Hash): {ip_hash[:8]}...")
        return {"success": True, "message": "Consentimento registrado com sucesso."}

    except Exception as e:
        logger.error(f"Erro ao registrar consentimento no MongoDB: {e}")
        raise HTTPException(status_code=500, detail="Erro interno ao registrar consentimento.")
