# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

"""Módulo de análise estrutural e determinística de sinais de URL para o projeto Phishio.

Este módulo opera exclusivamente sobre a biblioteca padrão do Python (urllib.parse, re, math,
dataclasses, ipaddress, typing), sem dependências externas e sem efetuar qualquer chamada
de rede ou I/O síncrono.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import ipaddress
import math
import re
from typing import List, Optional, Sequence, Tuple
import urllib.parse


@dataclass(frozen=True)
class UrlSignal:
    """Representação imutável de um sinal ou anomalia individual detectado na URL."""

    code: str
    name: str
    weight: float
    detail: str
    category: str = "estrutural"


@dataclass(frozen=True)
class UrlAnalysisResult:
    """Resultado consolidado da análise de sinais da URL."""

    raw_url: str
    normalized_url: str
    is_valid: bool
    scheme: str
    hostname: str
    path: str
    query: str
    port: Optional[int]
    entropy_host: float
    entropy_path: float
    signals: Tuple[UrlSignal, ...] = field(default_factory=tuple)
    risk_score: float = 0.0
    reasons: Tuple[str, ...] = field(default_factory=tuple)

    def has_signal(self, signal_code: str) -> bool:
        """Verifica se um sinal específico foi disparado."""
        return any(s.code == signal_code for s in self.signals)


class EntropyCalculator:
    """Calculador estático de entropia de Shannon sobre strings."""

    @staticmethod
    def calculate(text: Optional[str]) -> float:
        """
        Calcula a entropia de Shannon: H(X) = - sum(P(x) * log2(P(x))).

        Retorna 0.0 para strings vazias, nulas ou unitárias, garantindo
        que não ocorram exceções de divisão por zero ou domínio matemático.
        """
        if not text:
            return 0.0

        length = len(text)
        if length <= 1:
            return 0.0

        frequencies: dict[str, int] = {}
        for char in text:
            frequencies[char] = frequencies.get(char, 0) + 1

        entropy = 0.0
        for count in frequencies.values():
            prob = count / length
            if prob > 0.0:
                entropy -= prob * math.log2(prob)

        return round(entropy, 4)


class UrlParser:
    """Parser e sanitizador de URLs sem dependências de rede."""

    @staticmethod
    def parse_safely(raw_url: Optional[str]) -> Tuple[bool, urllib.parse.ParseResult, str, str]:
        """
        Normaliza e parseia a URL recebida.

        Retorna uma tupla contendo:
        (is_valid, parsed_result, normalized_url, hostname_limpo)
        """
        if raw_url is None or not isinstance(raw_url, str):
            empty_parse = urllib.parse.urlparse("")
            return False, empty_parse, "", ""

        sanitized = raw_url.strip()
        if not sanitized:
            empty_parse = urllib.parse.urlparse("")
            return False, empty_parse, "", ""

        # Previne strings gigantes para mitigar ataques de DoS por regex
        if len(sanitized) > 4096:
            sanitized = sanitized[:4096]

        url_para_parse = sanitized
        # Se a URL não contiver esquema, prefixa para possibilitar decomposição em netloc e path
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", sanitized):
            url_para_parse = "http://" + sanitized

        try:
            parsed = urllib.parse.urlparse(url_para_parse)
        except Exception:
            empty_parse = urllib.parse.urlparse("")
            return False, empty_parse, sanitized, ""

        hostname = (parsed.hostname or "").lower().strip()
        # Validação básica de consistência do hostname
        is_valid = bool(hostname or parsed.netloc)

        return is_valid, parsed, sanitized, hostname


class BaseUrlSignalRule(ABC):
    """Contrato base abstrato para criação de regras/detectores de sinais de URL (OCP/DIP)."""

    @abstractmethod
    def evaluate(
        self,
        raw_url: str,
        parsed: urllib.parse.ParseResult,
        hostname: str,
        entropy_host: float,
        entropy_path: float,
    ) -> Optional[UrlSignal]:
        """Avalia a URL e retorna uma instância de UrlSignal caso a anomalia seja detectada."""
        pass


class PunycodeSignalRule(BaseUrlSignalRule):
    """Detecta uso de Punycode (xn--) no hostname, comum em ataques homógrafos."""

    def evaluate(
        self,
        raw_url: str,
        parsed: urllib.parse.ParseResult,
        hostname: str,
        entropy_host: float,
        entropy_path: float,
    ) -> Optional[UrlSignal]:
        if "xn--" in hostname:
            return UrlSignal(
                code="PUNYCODE_DETECTED",
                name="Domínio Internacionalizado (Punycode)",
                weight=0.35,
                detail="Uso de codificação Punycode (xn--) no domínio, frequentemente associado a ataques homógrafos.",
                category="spoofing",
            )
        return None


class NonAsciiSignalRule(BaseUrlSignalRule):
    """Detecta caracteres fora do padrão ASCII na URL original ou no hostname."""

    def evaluate(
        self,
        raw_url: str,
        parsed: urllib.parse.ParseResult,
        hostname: str,
        entropy_host: float,
        entropy_path: float,
    ) -> Optional[UrlSignal]:
        try:
            raw_url.encode("ascii")
        except UnicodeEncodeError:
            return UrlSignal(
                code="NON_ASCII_CHARS",
                name="Caracteres Não-ASCII",
                weight=0.25,
                detail="Presença de caracteres especiais ou não-ASCII na URL, técnica empregada para ofuscar nomes legítimos.",
                category="ofuscação",
            )
        return None


class IpHostSignalRule(BaseUrlSignalRule):
    """Detecta o uso de endereço IP numérico direto (IPv4 ou IPv6) no lugar de domínio."""

    def evaluate(
        self,
        raw_url: str,
        parsed: urllib.parse.ParseResult,
        hostname: str,
        entropy_host: float,
        entropy_path: float,
    ) -> Optional[UrlSignal]:
        if not hostname:
            return None

        # Trata IPv6 literal entre colchetes
        host_to_check = hostname.strip("[]")
        try:
            ipaddress.ip_address(host_to_check)
            return UrlSignal(
                code="IP_AS_HOSTNAME",
                name="Endereço IP no Host",
                weight=0.40,
                detail="O link utiliza um endereço IP direto em vez de um nome de domínio registrado.",
                category="infraestrutura",
            )
        except ValueError:
            return None


class AtSymbolSignalRule(BaseUrlSignalRule):
    """Detecta o caractere '@' na autoridade da URL, usado para ofuscar o destino real."""

    def evaluate(
        self,
        raw_url: str,
        parsed: urllib.parse.ParseResult,
        hostname: str,
        entropy_host: float,
        entropy_path: float,
    ) -> Optional[UrlSignal]:
        # O caractere '@' antes do hostname real engana navegadores antigos e usuários desatentos
        if "@" in parsed.netloc:
            return UrlSignal(
                code="AT_SYMBOL_OBFUSCATION",
                name="Ofuscação com Caractere @",
                weight=0.30,
                detail="Presença do caractere '@' na URL, técnica de ofuscação para esconder o destino autêntico.",
                category="ofuscação",
            )
        return None


class ExcessiveSubdomainsRule(BaseUrlSignalRule):
    """Detecta quantidade anormal de subdomínios (tentativa de emular marcas ou cadeias falsas)."""

    def evaluate(
        self,
        raw_url: str,
        parsed: urllib.parse.ParseResult,
        hostname: str,
        entropy_host: float,
        entropy_path: float,
    ) -> Optional[UrlSignal]:
        if not hostname:
            return None

        # Não analisa se for IP
        try:
            ipaddress.ip_address(hostname.strip("[]"))
            return None
        except ValueError:
            pass

        parts = [p for p in hostname.split(".") if p]
        # Mais de 4 segmentos (ex: a.b.c.dominio.com.br) sinaliza complexidade suspeita
        if len(parts) >= 5:
            return UrlSignal(
                code="EXCESSIVE_SUBDOMAINS",
                name="Excesso de Subdomínios",
                weight=0.20,
                detail=f"Domínio com estrutura excessivamente profunda ({len(parts)} níveis), comum em páginas falsas.",
                category="estrutural",
            )
        return None


class ExcessiveHyphensRule(BaseUrlSignalRule):
    """Detecta múltiplos hífens no hostname, padrão frequente em typosquatting."""

    def evaluate(
        self,
        raw_url: str,
        parsed: urllib.parse.ParseResult,
        hostname: str,
        entropy_host: float,
        entropy_path: float,
    ) -> Optional[UrlSignal]:
        if not hostname:
            return None

        hyphen_count = hostname.count("-")
        if hyphen_count >= 3:
            return UrlSignal(
                code="EXCESSIVE_HYPHENS",
                name="Múltiplos Hífens no Domínio",
                weight=0.15,
                detail=f"Domínio contém quantidade elevada de hífens ({hyphen_count}), padrão comum em imitação de marcas.",
                category="typosquatting",
            )
        return None


class HighEntropyHostRule(BaseUrlSignalRule):
    """Detecta entropia excessiva no hostname (indicativo de domínios DGA / aleatórios)."""

    def evaluate(
        self,
        raw_url: str,
        parsed: urllib.parse.ParseResult,
        hostname: str,
        entropy_host: float,
        entropy_path: float,
    ) -> Optional[UrlSignal]:
        if not hostname:
            return None

        # Desconsidera TLDs comuns para focar no rótulo principal
        labels = [p for p in hostname.split(".") if p]
        if not labels:
            return None

        # Rótulo de maior relevância geralmente é o SLD
        main_label = labels[0] if len(labels) == 1 else labels[-2]
        label_entropy = EntropyCalculator.calculate(main_label)

        # Rótulo com pelo menos 9 caracteres e entropia alta indica geração aleatória
        if len(main_label) >= 9 and label_entropy >= 3.6:
            return UrlSignal(
                code="HIGH_ENTROPY_HOST",
                name="Alta Aleatoriedade no Domínio",
                weight=0.25,
                detail=f"Nome de domínio com alta taxa de aleatoriedade/entropia ({label_entropy:.2f}), característico de domínios DGA.",
                category="algorítmico",
            )
        return None


class NonStandardPortRule(BaseUrlSignalRule):
    """Detecta uso de portas web não convencionais para tráfego HTTP/HTTPS."""

    STANDARD_PORTS = {80, 443, 8080, 8443, None}

    def evaluate(
        self,
        raw_url: str,
        parsed: urllib.parse.ParseResult,
        hostname: str,
        entropy_host: float,
        entropy_path: float,
    ) -> Optional[UrlSignal]:
        try:
            port = parsed.port
        except ValueError:
            return UrlSignal(
                code="INVALID_PORT",
                name="Porta Inválida",
                weight=0.25,
                detail="A URL especifica um valor de porta fora dos padrões suportados.",
                category="estrutural",
            )

        if port not in self.STANDARD_PORTS:
            return UrlSignal(
                code="NON_STANDARD_PORT",
                name="Porta Não Convencional",
                weight=0.20,
                detail=f"O link direciona o tráfego para a porta não convencional :{port}.",
                category="infraestrutura",
            )
        return None


class SuspiciousPathPatternsRule(BaseUrlSignalRule):
    """Detecta padrões suspeitos no path (ex.: barras duplicadas ou diretórios especiais)."""

    def evaluate(
        self,
        raw_url: str,
        parsed: urllib.parse.ParseResult,
        hostname: str,
        entropy_host: float,
        entropy_path: float,
    ) -> Optional[UrlSignal]:
        path = parsed.path or ""

        if "//" in path:
            return UrlSignal(
                code="DOUBLE_SLASH_IN_PATH",
                name="Barras Duplicadas no Caminho",
                weight=0.15,
                detail="Presença de barras consecutivas no caminho, frequente em desvios de rota e redirecionamentos.",
                category="estrutural",
            )

        if "../" in path or "..\\" in path:
            return UrlSignal(
                code="PATH_TRAVERSAL_PATTERN",
                name="Tentativa de Path Traversal",
                weight=0.30,
                detail="Padrão de navegação reversa de diretório ('../') detectado no caminho da URL.",
                category="ataque",
            )

        return None


class ExcessiveLengthRule(BaseUrlSignalRule):
    """Detecta extensões ou caminhos desproporcionalmente longos para esconder conteúdo."""

    def evaluate(
        self,
        raw_url: str,
        parsed: urllib.parse.ParseResult,
        hostname: str,
        entropy_host: float,
        entropy_path: float,
    ) -> Optional[UrlSignal]:
        if len(raw_url) > 250:
            return UrlSignal(
                code="EXCESSIVE_URL_LENGTH",
                name="URL Excessivamente Longa",
                weight=0.15,
                detail=f"Comprimento da URL muito elevado ({len(raw_url)} caracteres), utilizado para dificultar inspeção visual.",
                category="estrutural",
            )
        return None


class UrlAnalyzer:
    """
    Analisador orquestrador de sinais de URL para detecção determinística de anomalias.

    Segue os princípios SOLID:
    - SRP: Orquestra a execução de regras e compõe o resultado final.
    - OCP: Permite injeção de novas regras estendendo BaseUrlSignalRule.
    - DIP: Consumidores dependem apenas do contrato de saída UrlAnalysisResult.
    """

    def __init__(self, rules: Optional[Sequence[BaseUrlSignalRule]] = None):
        """Inicializa o analisador com regras padrão ou fornecidas por injeção de dependência."""
        if rules is not None:
            self._rules = list(rules)
        else:
            self._rules = [
                PunycodeSignalRule(),
                NonAsciiSignalRule(),
                IpHostSignalRule(),
                AtSymbolSignalRule(),
                ExcessiveSubdomainsRule(),
                ExcessiveHyphensRule(),
                HighEntropyHostRule(),
                NonStandardPortRule(),
                SuspiciousPathPatternsRule(),
                ExcessiveLengthRule(),
            ]

    def analyze(self, raw_url: Optional[str]) -> UrlAnalysisResult:
        """
        Executa a análise completa da URL de forma síncrona, pura e determinística.

        Garante tolerância a valores nulos, vazios, formatos atípicos e não-ASCII.
        """
        is_valid, parsed, normalized_url, hostname = UrlParser.parse_safely(raw_url)

        if not is_valid:
            return UrlAnalysisResult(
                raw_url=raw_url if raw_url is not None else "",
                normalized_url="",
                is_valid=False,
                scheme="",
                hostname="",
                path="",
                query="",
                port=None,
                entropy_host=0.0,
                entropy_path=0.0,
                signals=(),
                risk_score=0.0,
                reasons=("URL inválida ou ausente.",),
            )

        entropy_host = EntropyCalculator.calculate(hostname)
        entropy_path = EntropyCalculator.calculate(parsed.path)

        detected_signals: List[UrlSignal] = []
        for rule in self._rules:
            signal = rule.evaluate(
                raw_url=normalized_url,
                parsed=parsed,
                hostname=hostname,
                entropy_host=entropy_host,
                entropy_path=entropy_path,
            )
            if signal:
                detected_signals.append(signal)

        # Cálculo do score de risco composto da URL
        # Aplica soma ponderada com saturação em 1.0
        raw_score = sum(s.weight for s in detected_signals)
        risk_score = round(min(1.0, raw_score), 4)

        # Montagem das justificativas estruturadas
        reasons = tuple(s.detail for s in detected_signals)

        try:
            port = parsed.port
        except ValueError:
            port = None

        return UrlAnalysisResult(
            raw_url=raw_url if raw_url is not None else "",
            normalized_url=normalized_url,
            is_valid=True,
            scheme=parsed.scheme or "http",
            hostname=hostname,
            path=parsed.path or "",
            query=parsed.query or "",
            port=port,
            entropy_host=entropy_host,
            entropy_path=entropy_path,
            signals=tuple(detected_signals),
            risk_score=risk_score,
            reasons=reasons,
        )


# Instância singleton padrão para importação direta e reuso sem re-alocação
default_url_analyzer = UrlAnalyzer()


def analyze_url(url: Optional[str]) -> UrlAnalysisResult:
    """Função utilitária de conveniência que invoca o analisador padrão."""
    return default_url_analyzer.analyze(url)
