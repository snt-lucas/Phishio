# Analisador Estrutural de Sinais de URL - Phishio

## 1. Contexto e Motivacao (Por que)

O Phishio foi originalmente concebido com um motor de deteccao fundamentado na analise textual do DOM atraves de TF-IDF e Similaridade de Cosseno (implementado em `runtime/core/SearchEngine.py`), aliado a um mecanismo de reputacao e cache no Firestore (`runtime/main.py`).

Embora o modelo de similaridade textual seja eficaz para identificar clonagem de conteudo e emulacao semantica de marcas conhecidas, ele apresenta vulnerabilidades e custos operacionais em cenarios especificos:

1. **Ataques baseados exclusivamente no link:** Golpes que utilizam dominios homografos (Punycode `xn--`), caracteres cirilicos/nao-ASCII visualmente identicos aos latinos (typosquatting), ou ofuscacao por enderecos IP diretos e credenciais falsas (`usuario@alvo`).
2. **Latencia do Handshake de Conteudo:** O fluxo atual exige requisitar o DOM (`needs_content`), esperar a extracao no navegador pelo `content.js` e transmitir pacotes relativamente pesados de texto/HTML.
3. **Ausencia de Explicabilidade:** O modelo vetorial produz apenas um numero continuo (score de similaridade cosseno entre 0.0 e 1.0), sem prover justificativas estruturadas que expliquem ao usuario final os motivos do bloqueio ou da suspeita.

A criacao de um analisador deterministico e puramente estrutural de URLs preenche essa lacuna, permitindo filtrar anomalias imediatamente, compor scores ponderados com a analise textual e fornecer explicabilidade direta para a extensao.

---

## 2. Arquitetura e Decisoes de Design (Como)

### 2.1. Localizacao e Camadas

O modulo foi implementado em:
`runtime/core/UrlAnalyzer.py`

Esta localizacao respeita a divisao arquitetural do Phishio:
* `runtime/core/`: Camada de dominio e motores analiticos centrais (`SearchEngine.py`, `Linguistic.py`, `GeoLocator.py`, `Config.py`, `UrlAnalyzer.py`).
* `runtime/`: Camada de apresentacao/servico HTTP FastAPI (`main.py`) e operacoes de infraestrutura (`ingest_firestore.py`).
* `extension/`: Camada cliente (navegador Manifest V3).
* `tests/`: Bateria de testes de integracao e unitarios.

O analisador foi desenvolvido como um modulo de funcoes e classes puras:
* Zero dependencias externas (utiliza estritamente `urllib.parse`, `re`, `math`, `dataclasses`, `ipaddress`, `typing`).
* Zero chamadas de rede síncronas ou assincronas (nao realiza requisicoes HTTP nem resolucoes de DNS).
* Zero operacoes de I/O em disco ou banco de dados.
* Execucao ultrarrapida em CPU na ordem de microsegundos.

---

### 2.2. Aplicacao dos Principios SOLID

1. **Single Responsibility Principle (SRP):**
   * `EntropyCalculator`: Responsabilidade unica de calcular a Entropia de Shannon sobre cadeias de caracteres com tratamento defensivo.
   * `UrlParser`: Responsabilidade unica de sanitizar, normalizar e decompor URLs brutas.
   * `BaseUrlSignalRule` (e suas derivadas): Cada regra avalia uma unica anomalia especifica (ex.: `PunycodeSignalRule` avalia apenas `xn--`).
   * `UrlAnalyzer`: Orquestra a aplicacao das regras e consolida os resultados.

2. **Open/Closed Principle (OCP):**
   * Novas regras de deteccao de URL podem ser criadas estendendo a classe abstrata `BaseUrlSignalRule` e injetadas no construtor de `UrlAnalyzer(rules=[...])` sem necessidade de alterar o codigo do orquestrador ou das demais regras.

3. **Liskov Substitution Principle (LSP):**
   * Todas as regras implementam o metodo `evaluate(...)` retornando `Optional[UrlSignal]`. Qualquer regra concreta pode ser substituida por outra sem quebrar o fluxo do analisador.

4. **Interface Segregation e Dependency Inversion Principle (DIP):**
   * Consumidores do modulo (como `SearchEngine.py` ou `main.py`) dependem exclusivamente dos contratos imutaveis `UrlAnalysisResult` e `UrlSignal`, sem acoplamento com detalhes internos de implementacao, regex ou bibliotecas matematicas.

---

### 2.3. Contratos de Dados (Data Contracts)

Foram definidos contratos imutaveis via `@dataclass(frozen=True)`:

#### `UrlSignal`
Representa uma anomalia isolada:
* `code: str` (identificador unico do sinal, ex.: `PUNYCODE_DETECTED`)
* `name: str` (nome amigavel do sinal)
* `weight: float` (peso do sinal no score, entre 0.0 e 1.0)
* `detail: str` (descricao explicativa legivel em portugues para a interface)
* `category: str` (classificacao da ameaca: `spoofing`, `infraestrutura`, `ofuscação`, etc.)

#### `UrlAnalysisResult`
Representa a avaliacao consolidada:
* `raw_url: str`: URL original fornecida.
* `normalized_url: str`: URL normalizada com esquema padrao.
* `is_valid: bool`: Indicador booleano de consistencia sintatica.
* `scheme: str`, `hostname: str`, `path: str`, `query: str`, `port: Optional[int]`: Segmentos estruturados.
* `entropy_host: float`: Entropia calculada sobre o hostname.
* `entropy_path: float`: Entropia calculada sobre o caminho.
* `signals: Tuple[UrlSignal, ...]`: Tupla imutavel contendo todos os sinais disparados.
* `risk_score: float`: Score normalizado e saturado no intervalo `[0.0, 1.0]`.
* `reasons: Tuple[str, ...]`: Lista de explicacoes em linguagem natural prontas para consumo na UI.

---

### 2.4. Tratamento Seguro de Casos de Borda e Entropia

O calculo de Entropia de Shannon e governado por:
$H(X) = - \sum_{i} P(x_i) \log_2 P(x_i)$

O calculador estatico `EntropyCalculator.calculate(text)` trata defensivamente:
* Entradas nulas (`None`) ou vazias (`""`) retornam `0.0`.
* Strings de tamanho 1 (ex.: `"a"`) ou repetitivas (`"aaaa"`) retornam `0.0`.
* Strings com distribuicao uniforme de dois caracteres (`"ab"`) retornam `1.0`.
* Nao ha possibilidade de `ZeroDivisionError` ou erro de dominio matematico em `math.log2`.

O sanitizador `UrlParser.parse_safely(raw_url)` trata:
* URLs sem esquema informado (ex.: `site.com/login`) prefixando `http://` para possibilitar a separacao correta entre `netloc` e `path`.
* URLs com espacos em branco ou maiusculas.
* Strings com mais de 4096 caracteres sao truncadas para mitigar ataques de sobrecarga.
* URLs invalidas retornam um `UrlAnalysisResult` seguro com `is_valid=False` e motivo descritivo.

---

### 2.5. Catalogo de Sinais Estruturais Implementados

1. **`PUNYCODE_DETECTED` (Peso 0.35):** Presenca de `xn--` no hostname (ataque homografo).
2. **`NON_ASCII_CHARS` (Peso 0.25):** Caracteres fora da tabela ASCII na URL ou dominio.
3. **`IP_AS_HOSTNAME` (Peso 0.40):** Uso de IPv4 ou IPv6 direto no lugar de nome de dominio.
4. **`AT_SYMBOL_OBFUSCATION` (Peso 0.30):** Caractere `@` na secao de autoridade da URL.
5. **`EXCESSIVE_SUBDOMAINS` (Peso 0.20):** Cinco ou mais niveis de subdominios.
6. **`EXCESSIVE_HYPHENS` (Peso 0.15):** Tres ou mais hifens no nome do dominio.
7. **`HIGH_ENTROPY_HOST` (Peso 0.25):** Entropia elevada em dominios longos (DGA).
8. **`NON_STANDARD_PORT` (Peso 0.20):** Portas diferentes de 80, 443, 8080 e 8443.
9. **`DOUBLE_SLASH_IN_PATH` (Peso 0.15):** Barras duplas consecutivas no caminho (`//`).
10. **`PATH_TRAVERSAL_PATTERN` (Peso 0.30):** Padrão de subida de diretorio (`../` ou `..\`).
11. **`EXCESSIVE_URL_LENGTH` (Peso 0.15):** URLs com mais de 250 caracteres.

---

## 3. Impactos da Implementacao (Quais os impactos)

### 3.1. Impacto no Desempenho e Recursos
* A analise estrutural executa em menos de 1 milissegundo (23 testes unitarios foram executados em 0.004s).
* Nao consome conexoes de banco, memoria adicional alem do escopo local da requisicao, nem depende de quotas externas.

### 3.2. Retrocompatibilidade Total
* A implementacao nao alterou os arquivos existentes nem alterou contratos em producao.
* A adicao do modulo cria a base para que a proxima micro-etapa estenda `CheckUrlResponse` de forma opcional com `reasons: list[str] = []` sem quebrar clientes legados.

### 3.3. Explicabilidade (XAI) para o Usuario Final
* A extensao podera substituir telas genericas ("Identificamos esta pagina como fraudulenta!") por listas claras dos fatores de risco ("Uso de codificacao Punycode no dominio", "Acesso via endereco IP direto", etc.).

### 3.4. Testabilidade
* Criacao de `tests/test_url_analyzer.py` contendo 23 casos de teste cobrindo casos validos, combinacoes compostas, regras individuais e saturacao de scores.
* Compativeis tanto com `unittest` nativo do Python quanto com `pytest`.

---

## 4. Integracao no Fluxo Principal (`runtime/main.py`)

O endpoint `POST /check_url` foi evoluido para operar de forma hibrida em tres etapas encadeadas, mantendo total retrocompatibilidade de contrato:

1. **Analise Estrutural Imediata (sem I/O):** Antes mesmo do handshake de conteudo, `default_url_analyzer.analyze(url)` calcula `url_score` e `reasons`.
2. **Fast-Path Estrutural (`URL_FAST_BLOCK_THRESHOLD = 0.75`):** Quando a requisicao chega sem `dom` (handshake inicial) e a URL atinge `url_score >= 0.75`, a API bloqueia imediatamente (`status="phishing"`), registra a ocorrencia no cache MongoDB com `detection_source="url_analyzer"` e evita a transmissao do DOM pela extensao. Caso contrario, retorna `status="needs_content"` ja acompanhado de `url_score` e `reasons` preliminares.
3. **Composicao Hibrida (Noisy-OR):** Quando o DOM e enviado para o `SearchEngine`, o score vetorial ($S_{\text{vec}}$) e o score estrutural da URL ($S_{\text{url}}$) sao combinados por:
   $$S_{\text{final}} = \min\left(1.0,\; S_{\text{vec}} + S_{\text{url}} - (S_{\text{vec}} \cdot S_{\text{url}})\right)$$
   - Valores de limiar aplicados ao score combinado: `>= 0.75` (`phishing`), `>= 0.40` (`suspicious`) e `< 0.40` (`safe`).
   - Quando `url_score == 0.0`, o comportamento equivale exatamente ao score vetorial original (`S_final = S_vec`).
4. **Contrato `CheckUrlResponse` Retrocompatível:** Foram adicionados os campos opcionais `url_score: float = 0.0` e `reasons: list[str] = []`, preservando `status` e `score` para clientes legados.

