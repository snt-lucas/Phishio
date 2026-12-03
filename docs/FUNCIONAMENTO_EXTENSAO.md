# Como a Extensão do Phishio Funciona (ou: A Verdade Sobre o Nosso "Data Center")

Se você acabou de instalar a extensão do Phishio no Chrome esperando que ela opere com a disponibilidade eterna de um cluster da AWS espalhado por três continentes, respire fundo e pegue um café: **o nosso servidor de produção é, literalmente, o notebook do desenvolvedor**.

Sim, ele tem nome chique e HTTPS válido via proxy reverso (`https://desktop-3g6tb06.tail6d66e2.ts.net/`), mas por baixo dos panos quem atende cada requisição é uma máquina física rodando WSL, Docker e Tailscale Funnel. E, exatamente como qualquer ser humano depois das duas da manhã, esse servidor pode estar **desligado** — ou, quando você acha que está tudo certo, ele precisa estar **ligado, acordado e com os contêineres de pé** para a mágica acontecer.

---

## 1. Por que a extensão pode não funcionar do nada?

A extensão no navegador é apenas a ponta visível (o cliente Manifest V3). Toda a inteligência pesada — cache de reputação no MongoDB, motor vetorial TF-IDF e registro de consentimento LGPD — mora dentro do backend FastAPI.

Por conta disso, a extensão depende de um alinhamento planetário de **quatro peças ligadas ao mesmo tempo** no computador hospedeiro:

1. **O notebook precisa estar ligado e sem hibernar:** se a tampa fechar, a bateria zerar ou o Windows resolver tirar um cochilo, o endereço `https://desktop-3g6tb06.tail6d66e2.ts.net/` entra em silêncio absoluto e a extensão não consegue consultar a API.
2. **O WSL e o Docker de Produção precisam estar rodando:** os contêineres `phishio-api-prod` (porta `8000`) e `phishio-mongo-prod` (porta `27017`) precisam estar ativos. Se o Docker parar, não há API respondendo.
3. **O Tailscale precisa estar conectado:** a máquina precisa estar autenticada na rede da Tailscale para manter o túnel de pé.
4. **O Tailscale Funnel precisa estar ativo em segundo plano:** sem o Funnel direcionando o tráfego público HTTPS para a porta local `8000`, ninguém de fora (e nem a própria extensão apontando para o domínio `.ts.net`) alcança o backend.

**Resumo da ópera:** se o escudo da extensão ficar só cinza, ou se a tela de aceite LGPD reclamar que a API está indisponível, não significa necessariamente que um meteoro atingiu o código — muitas vezes o "data center" só foi almoçar com a tampa fechada ou o servidor ainda precisa ser ligado.

*(Observação de degradação graciosa: quando a API não responde no handshake inicial, a extensão limpa o badge e evita ficar tentando empurrar o DOM da página pela rede à toa, mantendo sua navegação normal sem travar o Chrome.)*

---

## 2. Como mantemos Produção (`8000`) e Desenvolvimento (`8001`) sem guerra civil

No Phishio, produção e desenvolvimento dividem a mesma casa, mas nunca o mesmo quarto. Os dois ambientes são isolados em portas, contêineres, bancos e pastas distintas no Docker Compose:

| Ambiente | Porta da API | Porta do MongoDB | Dados e Variáveis | Onde responde |
| :--- | :--- | :--- | :--- | :--- |
| **Produção (`prod`)** | `8000` | `27017` | `.env.prod` e `data/prod` | `https://desktop-3g6tb06.tail6d66e2.ts.net/` (via Tailscale Funnel) |
| **Desenvolvimento (`dev`)** | `8001` | `27018` | `.env.dev` e `data/dev` | `http://localhost:8001` (somente local) |

A regra de ouro para manter conflito zero é simples: **o Tailscale Funnel pertence exclusivamente à porta `8000`**. Assim, experimentos, prints de debug e testes locais na porta `8001` nunca vazam para quem está usando o endereço público.

### Passo a passo operacional para quem mantém o servidor

1. **Fixar o Tailscale Funnel na porta de produção (`8000`):**
   ```bash
   tailscale funnel --bg 8000
   ```
   **Como confirmar:** rode `tailscale funnel status` e verifique se `https://desktop-3g6tb06.tail6d66e2.ts.net` aponta exclusivamente para `***.*.*.*:8000`, sem qualquer menção à porta `8001`.

2. **Subir o ambiente de desenvolvimento isolado (`8001`):**
   ```bash
   docker compose -f docker-compose.dev.yml up -d --build
   ```
   **Como confirmar:** acesse `http://localhost:8001/` para testar suas alterações locais enquanto `https://desktop-3g6tb06.tail6d66e2.ts.net/` continua atendendo tranquilamente quem depende da produção.

3. **Alternar a extensão entre Produção e Desenvolvimento sem editar o túnel:**
   A configuração padrão mora em [`extension/config.js`](../extension/config.js) (`PhishioConfig.DEFAULT_API_ENDPOINT`), já apontando para o proxy reverso HTTPS (`https://desktop-3g6tb06.tail6d66e2.ts.net/`). Para apontar sua extensão local para o ambiente `dev` durante os testes, abra o DevTools do *Service Worker* (`background.js`) e rode:
   ```js
   chrome.storage.local.set({ apiEndpoint: "http://localhost:8001" });
   ```
   Terminou de testar? Remova o override para voltar instantaneamente ao endpoint HTTPS de produção:
   ```js
   chrome.storage.local.remove("apiEndpoint");
   ```

---

## 3. Como outras pessoas instalam e testam a extensão

Como a extensão ainda não foi publicada na Chrome Web Store (ainda não existe um botão mágico de "Instalar no Chrome" na loja oficial), qualquer avaliador ou usuário de teste precisa seguir o ritual clássico de desenvolvedor:

1. Baixar os arquivos da extensão (a pasta `extension/` deste repositório ou o pacote da release).
2. Abrir `chrome://extensions` no Google Chrome.
3. Ativar a chave **Modo do desenvolvedor** no canto superior direito.
4. Clicar em **Carregar sem compactação** e selecionar a pasta `extension/`.
5. Aceitar os termos LGPD na aba inicial (`welcome.html`) — lembrando, claro, de conferir se o servidor hospedeiro está ligado naquele momento.

---

## 4. Cuidados práticos, limites físicos e segurança

Rodar um servidor de produção no próprio notebook é libertador para o bolso (custo zero de nuvem), mas cobra atenção em quatro pontos:

* **Não misturar os bancos e pastas de dados:** mantenha `.env.dev` e `data/dev` completamente separados de `.env.prod` e `data/prod`. Dados sintéticos ou testes caóticos de desenvolvimento não devem contaminar a base de reputação de produção (`mongo-prod`).
* **Desligar o `dev` quando terminar de programar:** o ambiente de desenvolvimento roda com `--reload` e reserva mais memória com o cache WiredTiger do `mongo-dev`. Quando encerrar o expediente, rode:
  ```bash
  docker compose -f docker-compose.dev.yml down
  ```
  Seu notebook (e a ventoinha dele) agradecem pela economia de RAM e CPU.
* **Limites do hardware sob carga:** como os contêineres compartilham os recursos do WSL/Docker da mesma máquina, picos simultâneos de requisições pesadas (análise vetorial de DOMs grandes) competem diretamente com tudo o que você estiver fazendo no computador e podem aumentar o tempo de resposta.
* **Responsabilidade na exposição pública:** o Tailscale Funnel coloca a porta `8000` diretamente na internet pública sob HTTPS. Garanta que apenas a API de produção (`phishio-api-prod`) esteja escutando ali, que as variáveis sensíveis permaneçam fora do Git e que nenhuma rota administrativa fique exposta sem proteção.
* **A pasta `data/` não vem de brinde:** mesmo que um desenvolvedor baixe o repositório para subir sua própria instância da extensão e do backend em casa, ele precisará dos artefatos binários de índice e geolocalização dentro da pasta `data/` (`document_map.json`, `norms.json`, `idf_warm.db`, `postings.bin` e `GeoLite2-City.mmdb`). Boa sorte construindo essa pasta do zero — como este repositório ainda é público no GitHub, infelizmente não podemos entregar todo o ouro de bandeja.
