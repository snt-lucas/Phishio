# Como a Extensão do Phishio Funciona (ou: A Verdade Sobre o Nosso "Data Center")

Se você acabou de instalar a extensão do Phishio no Chrome esperando que ela opere com a disponibilidade eterna de um cluster da AWS espalhado por três continentes, respire fundo e pegue um café: **o nosso servidor de produção é, literalmente, o notebook do desenvolvedor**.

Sim, ele tem nome chique e HTTPS válido via proxy reverso (`https://<SEU-HOST>.<SUA-TAILNET>.ts.net/`), mas por baixo dos panos quem atende cada requisição é uma máquina física rodando WSL, Docker e Tailscale Funnel. E, exatamente como qualquer ser humano depois das duas da manhã, esse servidor pode estar **desligado** — ou, quando você acha que está tudo certo, ele precisa estar **ligado, acordado e com os contêineres de pé** para a mágica acontecer.

---

## 1. Por que a extensão pode não funcionar do nada?

A extensão no navegador é apenas a ponta visível (o cliente Manifest V3). Toda a inteligência pesada — cache de reputação no MongoDB, motor vetorial TF-IDF e registro de consentimento LGPD — mora dentro do backend FastAPI.

Por conta disso, a extensão depende de um alinhamento planetário de **quatro peças ligadas ao mesmo tempo** no computador hospedeiro:

1. **O notebook precisa estar ligado e sem hibernar:** se a tampa fechar, a bateria zerar ou o Windows resolver tirar um cochilo, o endereço `https://<SEU-HOST>.<SUA-TAILNET>.ts.net/` entra em silêncio absoluto e a extensão não consegue consultar a API.
2. **O WSL e o Docker de Produção precisam estar rodando:** os contêineres `phishio-api-prod` (porta `8000` em `127.0.0.1`) e `phishio-mongo-prod` (porta `27017` em `127.0.0.1`) precisam estar ativos. Se o Docker parar, não há API respondendo.
3. **O Tailscale precisa estar conectado:** a máquina precisa estar autenticada na rede da Tailscale para manter o túnel de pé.
4. **O Tailscale Funnel precisa estar ativo em segundo plano:** sem o Funnel direcionando o tráfego público HTTPS para a porta local `8000`, ninguém de fora (e nem a própria extensão apontando para o domínio `.ts.net`) alcança o backend.

**Resumo da ópera:** se o escudo da extensão ficar só cinza, ou se a tela de aceite LGPD reclamar que a API está indisponível, não significa necessariamente que um meteoro atingiu o código — muitas vezes o "data center" só foi almoçar com a tampa fechada ou o servidor ainda precisa ser ligado.

*(Observação de degradação graciosa: quando a API não responde no handshake inicial, a extensão limpa o badge e evita ficar tentando empurrar o DOM da página pela rede à toa, mantendo sua navegação normal sem travar o Chrome.)*

---

## 2. Como mantemos Produção (`8000`) e Desenvolvimento (`8001`) sem guerra civil

No Phishio, produção e desenvolvimento dividem a mesma casa, mas nunca o mesmo quarto. Os dois ambientes são isolados em portas (presas ao loopback `127.0.0.1`), contêineres, bancos e pastas distintas no Docker Compose:

| Ambiente | Porta da API | Porta do MongoDB | Dados e Variáveis | Onde responde |
| :--- | :--- | :--- | :--- | :--- |
| **Produção (`prod`)** | `127.0.0.1:8000` | `127.0.0.1:27017` | `.env.prod` e `data/prod` | `https://<SEU-HOST>.<SUA-TAILNET>.ts.net/` (via Tailscale Funnel) |
| **Desenvolvimento (`dev`)** | `127.0.0.1:8001` | `127.0.0.1:27018` | `.env.dev` e `data/dev` | `http://localhost:8001` (somente local) |

A regra de ouro para manter conflito zero é simples: **o Tailscale Funnel pertence exclusivamente à porta `8000`**. Assim, experimentos, prints de debug e testes locais na porta `8001` nunca vazam para quem está usando o endereço público.

### Passo a passo operacional para quem mantém o servidor

#### Atalho diário ao ligar o Windows (um único comando no WSL)

Em vez de acordar Docker, Compose, Tailscale Funnel e runner manualmente toda manhã, execute [`scripts/start_wsl_services.sh`](../scripts/start_wsl_services.sh) dentro do WSL:

```bash
chmod +x scripts/start_wsl_services.sh
./scripts/start_wsl_services.sh
```

Opções úteis: `--status` (apenas checa se tudo está de pé), `--with-dev` (sobe também a porta `8001`) e `--build` (reconstrói a imagem da API antes de subir).

1. **Fixar o Tailscale Funnel na porta de produção (`8000`):**
   ```bash
   tailscale funnel --bg 8000
   ```
   **Como confirmar:** rode `tailscale funnel status` e verifique se `https://<SEU-HOST>.<SUA-TAILNET>.ts.net` aponta exclusivamente para `127.0.0.1:8000`, sem qualquer menção à porta `8001`.

2. **Subir o ambiente de desenvolvimento isolado (`8001`):**
   ```bash
   docker compose -f docker-compose.dev.yml up -d --build
   ```
   **Como confirmar:** acesse `http://localhost:8001/` para testar suas alterações locais enquanto `https://<SEU-HOST>.<SUA-TAILNET>.ts.net/` continua atendendo tranquilamente quem depende da produção.

3. **Gerar a configuração local da extensão (`config.local.js`) e alternar entre Prod e Dev:**
   Como este repositório é público, o endereço HTTPS privado e a `PHISHIO_API_KEY` não ficam chumbados no código versionado. O arquivo [`extension/config.js`](../extension/config.js) traz apenas um fallback seguro (`http://localhost:8000` sem chave) e lê em primeiro lugar o arquivo ignorado pelo Git `extension/config.local.js`. Para gerá-lo automaticamente a partir do seu `.env.prod`:
   ```bash
   python scripts/generate_extension_config.py --env-file .env.prod
   ```
   Para apontar sua extensão local temporariamente para o ambiente `dev` durante os testes, abra o DevTools do *Service Worker* (`background.js`) e rode:
   ```js
   chrome.storage.local.set({ apiEndpoint: "http://localhost:8001", apiKey: "" });
   ```
   Terminou de testar? Remova o override para voltar instantaneamente aos valores de `extension/config.local.js`:
   ```js
   chrome.storage.local.remove(["apiEndpoint", "apiKey"]);
   ```

---

## 3. Como outras pessoas instalam e testam a extensão

Como a extensão ainda não foi publicada na Chrome Web Store (ainda não existe um botão mágico de "Instalar no Chrome" na loja oficial), qualquer avaliador ou usuário de teste precisa seguir o ritual clássico de desenvolvedor:

1. Baixar os arquivos da extensão (a pasta `extension/` deste repositório ou o pacote da release) e gerar/incluir `extension/config.local.js` a partir do modelo [`extension/config.local.example.js`](../extension/config.local.example.js) com o endpoint e a `X-API-Key` do seu backend.
2. Abrir `chrome://extensions` no Google Chrome.
3. Ativar a chave **Modo do desenvolvedor** no canto superior direito.
4. Clicar em **Carregar sem compactação** e selecionar a pasta `extension/`.
5. Aceitar os termos LGPD na aba inicial (`welcome.html`) — lembrando, claro, de conferir se o servidor hospedeiro está ligado naquele momento.

---

## 4. Cuidados práticos, limites físicos e segurança

Rodar um servidor de produção no próprio notebook é libertador para o bolso (custo zero de nuvem), mas cobra atenção em cinco pontos:

* **Não misturar os bancos e pastas de dados:** mantenha `.env.dev` e `data/dev` completamente separados de `.env.prod` e `data/prod`. Dados sintéticos ou testes caóticos de desenvolvimento não devem contaminar a base de reputação de produção (`mongo-prod`).
* **Desligar o `dev` quando terminar de programar:** o ambiente de desenvolvimento roda com `--reload` e reserva mais memória com o cache WiredTiger do `mongo-dev`. Quando encerrar o expediente, rode:
  ```bash
  docker compose -f docker-compose.dev.yml down
  ```
  Seu notebook (e a ventoinha dele) agradecem pela economia de RAM e CPU.
* **Limites do hardware sob carga:** como os contêineres compartilham os recursos do WSL/Docker da mesma máquina, picos simultâneos de requisições pesadas (análise vetorial de DOMs grandes) competem diretamente com tudo o que você estiver fazendo no computador e podem aumentar o tempo de resposta. A API também impõe teto de payload (1 MB por padrão) e *rate limit* por IP para não deixar um curioso derrubar a máquina.
* **Responsabilidade na exposição pública:** o Tailscale Funnel coloca a porta `8000` na internet pública sob HTTPS. Garanta que apenas a API de produção (`phishio-api-prod`) esteja escutando ali, que `.env.prod` e `extension/config.local.js` permaneçam fora do Git, que `PHISHIO_API_KEY` e `LGPD_IP_SALT` estejam definidos via `.env.prod`/GitHub Secrets, e que `EXPOSE_DOCS=false` mantenha o Swagger desligado em produção.
* **A pasta `data/` não vem de brinde:** mesmo que um desenvolvedor baixe o repositório para subir sua própria instância da extensão e do backend em casa, ele precisará dos artefatos binários de índice e geolocalização dentro da pasta `data/` (`document_map.json`, `norms.json`, `idf_warm.db`, `postings.bin` e `GeoLite2-City.mmdb`). Boa sorte construindo essa pasta do zero — como este repositório ainda é público no GitHub, infelizmente não podemos entregar todo o ouro de bandeja.
