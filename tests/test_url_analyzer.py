# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

"""Testes unitários abrangentes para o módulo de análise de sinais de URL (UrlAnalyzer).

Valida casos de borda, robustez a entradas nulas/inválidas, regras individuais de sinais,
cálculo determinístico de entropia e composições de score.
"""

import os
import sys
import unittest

# Garante que a raiz do projeto esteja no sys.path mesmo se executado diretamente
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from runtime.core.UrlAnalyzer import (
    EntropyCalculator,
    UrlParser,
    UrlAnalyzer,
    analyze_url,
    UrlSignal,
    BaseUrlSignalRule,
)


class TestEntropyCalculator(unittest.TestCase):
    """Bateria de testes para o cálculo de Entropia de Shannon."""

    def test_entradas_vazias_ou_nulas(self):
        self.assertEqual(EntropyCalculator.calculate(None), 0.0)
        self.assertEqual(EntropyCalculator.calculate(""), 0.0)

    def test_string_unitaria(self):
        self.assertEqual(EntropyCalculator.calculate("a"), 0.0)

    def test_string_repetitiva(self):
        # Caracteres idênticos possuem entropia nula
        self.assertEqual(EntropyCalculator.calculate("aaaaaaa"), 0.0)

    def test_dois_caracteres_uniformes(self):
        # Dois caracteres com probabilidade 0.5 cada -> H(X) = 1.0 bit
        self.assertAlmostEqual(EntropyCalculator.calculate("ab"), 1.0, places=3)
        self.assertAlmostEqual(EntropyCalculator.calculate("aabb"), 1.0, places=3)

    def test_alta_entropia_aleatoria(self):
        # String longa com alta diversidade de caracteres
        high_entropy_str = "abcdefghijklmnopqrstuvwxyz0123456789!@#$%^"
        entropy = EntropyCalculator.calculate(high_entropy_str)
        self.assertGreater(entropy, 4.5)


class TestUrlParser(unittest.TestCase):
    """Bateria de testes para o parser e normalizador de URLs."""

    def test_url_nula_ou_invalida(self):
        is_valid, parsed, normalized, host = UrlParser.parse_safely(None)
        self.assertFalse(is_valid)
        self.assertEqual(normalized, "")

        is_valid, parsed, normalized, host = UrlParser.parse_safely("")
        self.assertFalse(is_valid)

        is_valid, parsed, normalized, host = UrlParser.parse_safely("   ")
        self.assertFalse(is_valid)

    def test_url_sem_esquema(self):
        # Deve normalizar adicionando esquema padrão para possibilitar extração correta
        is_valid, parsed, normalized, host = UrlParser.parse_safely("meubanco.com.br/login")
        self.assertTrue(is_valid)
        self.assertEqual(host, "meubanco.com.br")
        self.assertEqual(parsed.path, "/login")

    def test_url_com_espacos_e_maiusculas(self):
        is_valid, parsed, normalized, host = UrlParser.parse_safely("   HTTPS://WWW.EXEMPLO.COM/TESTE   ")
        self.assertTrue(is_valid)
        self.assertEqual(host, "www.exemplo.com")


class TestUrlSignals(unittest.TestCase):
    """Testes específicos para cada regra de detecção de sinal."""

    def setUp(self):
        self.analyzer = UrlAnalyzer()

    def test_url_legitima_sem_sinais(self):
        res = self.analyzer.analyze("https://www.google.com/search?q=phishio")
        self.assertTrue(res.is_valid)
        self.assertEqual(res.risk_score, 0.0)
        self.assertEqual(len(res.signals), 0)
        self.assertEqual(len(res.reasons), 0)

    def test_punycode_detectado(self):
        res = self.analyzer.analyze("https://xn--gogle-qoa.com/login")
        self.assertTrue(res.is_valid)
        self.assertTrue(res.has_signal("PUNYCODE_DETECTED"))
        self.assertGreater(res.risk_score, 0.3)
        self.assertTrue(any("Punycode" in r for r in res.reasons))

    def test_caracteres_nao_ascii(self):
        res = self.analyzer.analyze("https://göogle.com/auth")
        self.assertTrue(res.is_valid)
        self.assertTrue(res.has_signal("NON_ASCII_CHARS"))

    def test_ip_direto_ipv4(self):
        res = self.analyzer.analyze("http://192.168.0.1/admin/login.php")
        self.assertTrue(res.is_valid)
        self.assertTrue(res.has_signal("IP_AS_HOSTNAME"))
        self.assertGreaterEqual(res.risk_score, 0.40)

    def test_ip_direto_ipv6(self):
        res = self.analyzer.analyze("http://[::1]:8080/dashboard")
        self.assertTrue(res.is_valid)
        self.assertTrue(res.has_signal("IP_AS_HOSTNAME"))

    def test_ofuscacao_com_arroba(self):
        res = self.analyzer.analyze("http://google.com@phishing-attack.com/login")
        self.assertTrue(res.is_valid)
        self.assertTrue(res.has_signal("AT_SYMBOL_OBFUSCATION"))

    def test_excesso_de_subdominios(self):
        res = self.analyzer.analyze("http://seguranca.cartao.itau.banco.atualizacao.site-malicioso.com/")
        self.assertTrue(res.is_valid)
        self.assertTrue(res.has_signal("EXCESSIVE_SUBDOMAINS"))

    def test_multiplos_hifens_no_dominio(self):
        res = self.analyzer.analyze("http://itau-unibanco-seguranca-login-confirmacao.com")
        self.assertTrue(res.is_valid)
        self.assertTrue(res.has_signal("EXCESSIVE_HYPHENS"))

    def test_alta_entropia_no_dominio_dga(self):
        # Nome gerado aleatoriamente com alta taxa de entropia
        res = self.analyzer.analyze("http://xk9q2m4z8w1p7r.com/auth")
        self.assertTrue(res.is_valid)
        self.assertTrue(res.has_signal("HIGH_ENTROPY_HOST"))

    def test_porta_nao_convencional(self):
        res = self.analyzer.analyze("http://exemplo-suspeito.com:1337/payload")
        self.assertTrue(res.is_valid)
        self.assertTrue(res.has_signal("NON_STANDARD_PORT"))
        self.assertEqual(res.port, 1337)

    def test_barras_duplicadas_e_path_traversal(self):
        res_double_slash = self.analyzer.analyze("http://exemplo.com//redirecionamento//login")
        self.assertTrue(res_double_slash.has_signal("DOUBLE_SLASH_IN_PATH"))

        res_traversal = self.analyzer.analyze("http://exemplo.com/files/../../etc/passwd")
        self.assertTrue(res_traversal.has_signal("PATH_TRAVERSAL_PATTERN"))

    def test_comprimento_excessivo(self):
        long_url = "http://exemplo.com/" + "a" * 260
        res = self.analyzer.analyze(long_url)
        self.assertTrue(res.has_signal("EXCESSIVE_URL_LENGTH"))


class TestCombinacoesEScore(unittest.TestCase):
    """Testes de combinação múltipla de sinais e cálculo de score."""

    def test_multiplas_anomalias_saturam_em_1(self):
        # URL acumulando Punycode, arroba, múltiplos hífens e porta não convencional
        url_critica = "http://fake-user@xn--gogle-seguranca-atualizacao.com:9999/login"
        res = analyze_url(url_critica)
        self.assertTrue(res.is_valid)
        self.assertGreaterEqual(len(res.signals), 3)
        # O score não deve ultrapassar 1.0 mesmo com soma maior
        self.assertLessEqual(res.risk_score, 1.0)
        self.assertGreater(res.risk_score, 0.70)
        self.assertEqual(len(res.reasons), len(res.signals))

    def test_url_invalida_retorna_objeto_seguro_com_motivo(self):
        res = analyze_url(None)
        self.assertFalse(res.is_valid)
        self.assertEqual(res.risk_score, 0.0)
        self.assertIn("URL inválida ou ausente.", res.reasons)

    def test_injecao_de_regra_customizada_ocp(self):
        # Demonstra o Princípio Aberto/Fechado (OCP) permitindo estender sem modificar código base
        class CustomTestRule(BaseUrlSignalRule):
            def evaluate(self, raw_url, parsed, hostname, entropy_host, entropy_path):
                if "teste-especial" in raw_url:
                    return UrlSignal(
                        code="TESTE_CUSTOMIZADO",
                        name="Regra de Teste Customizada",
                        weight=0.5,
                        detail="Sinal customizado disparado com sucesso.",
                    )
                return None

        analyzer_custom = UrlAnalyzer(rules=[CustomTestRule()])
        res = analyzer_custom.analyze("http://teste-especial.com")
        self.assertTrue(res.has_signal("TESTE_CUSTOMIZADO"))
        self.assertEqual(res.risk_score, 0.5)


if __name__ == "__main__":
    unittest.main()
