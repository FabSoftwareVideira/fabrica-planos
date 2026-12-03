# Validador de Planos de Ensino

Aplicação web do IFC Videira que avalia os planos de ensino (PDFs do SIGAA) com IA local e mostra o resultado num painel.

- O texto de cada PDF é extraído e separado em seções (ementa, objetivos, metodologia, cronograma, referências…). Um modelo local no [Ollama](https://ollama.com) (padrão `qwen2.5:7b`) avalia cada campo, e regras fixas conferem o que não depende da IA, como a contagem de referências e o horário de atendimento.
- Quando o curso tem o **ementário do PPC** em [`app/armazenamento/ementarios/`](app/armazenamento/ementarios/) (Ciência da Computação, Pedagogia e INFO, extraídos dos PPCs vigentes), a ementa e as referências de cada plano são **comparadas com as do PPC** por regra ([`app/avaliacao/ppc_comparar.py`](app/avaliacao/ppc_comparar.py)): cada tema da ementa do PPC é procurado no plano (a ementa fica OK com 80% dos temas, senão o plano aponta os que faltam), e cada referência do PPC é procurada pelo sobrenome do primeiro autor e pelas palavras do título, aceitando outra edição; as básicas do plano devem vir da bibliografia básica do PPC. O relatório do plano mostra a ementa e a bibliografia do PPC com o que foi encontrado. Para gerar o ementário de outro curso a partir do PDF do PPC: `docker compose -f docker-compose.dev.yml exec app python scripts/ementario_ppc.py PPC.pdf SIGLA > app/armazenamento/ementarios/SIGLA.json` (o PDF precisa estar dentro do repositório, que o contêiner monta; o script lê o ementário em tabela, como nos PPCs de CC e Pedagogia, ou em texto corrido, como no do INFO, e avisa as disciplinas da matriz sem ementa e as que casou pelo nome parecido).
- Esses arquivos são só a **carga inicial**: o ementário de cada curso fica no banco ([`app/armazenamento/ementario.py`](app/armazenamento/ementario.py)) e é mantido em **Coordenação → Ementário do PPC** (`/coordenacao/ementario`). A coordenação do curso (e a administração) edita o código, a ementa e as bibliografias de cada disciplina (uma referência por linha), vendo os temas que serão procurados nos planos, e inclui ou retira optativas; o NDE ou o NDB do curso só consulta. Cada alteração fica no histórico, com quem fez e o conteúdo anterior. Quando o PPC muda, **Importar PPC** recebe o PDF, extrai o ementário em segundo plano (cerca de um minuto) e mostra as disciplinas novas, as alteradas (com antes e depois) e as que não estão no PPC novo, para a coordenação escolher o que aplicar; nada muda antes disso, e as que saíram só são retiradas se marcadas. As avaliações já feitas não mudam: **Revalidar os planos** põe de novo na fila os planos enviados do período sem revisão humana nem assinatura, para compará-los com o ementário atual.
- Depois do login, todos começam em **Meus planos**. Cada disciplina mostra uma **linha do tempo** (envio, avaliação automática, revisão do núcleo docente, aprovação e assinatura) com o próximo passo, e o período mostra o **prazo** de envio com os dias que faltam. Sem disciplina vinculada, a página explica os primeiros passos; quem é do NDE/NDB vê o aviso de que pode ser sorteado para revisar e a lista de planos que esperam o seu parecer. Na **Visão da coordenação**, enquanto o curso não tem planos, um guia mostra o que fazer (montar o NDE/NDB, planejar e publicar as disciplinas, vincular os docentes).
- **Central de notificações:** o **sino** do cabeçalho mostra os avisos do sistema para cada pessoa (disciplinas publicadas, lembretes, planos para revisar, pareceres, plano sem revisor), com a contagem dos não lidos; abrir um aviso o marca como lido e leva à página dele, e `/avisos` lista todos. Os avisos chegam **sempre**, mesmo sem servidor de e-mail ou com o e-mail daquele tipo desligado pela coordenação (aí só o e-mail deixa de sair; o lembrete aos docentes, por exemplo, vai só para o sino). Todo dia, às 8h, a caixa é limpa: saem os avisos lidos há mais de `AVISOS_LIDOS_DIAS` dias (padrão 180) e qualquer aviso com mais de `AVISOS_MAX_DIAS` dias (padrão 365); o histórico de avisos por plano, da coordenação, fica.
- **Ajuda e acessibilidade:** botões **?** ao lado dos termos (núcleo docente, avaliação da IA, nível gov.br, parecer, etapas) explicam cada um; Meus planos tem um **tour** curto, que abre sozinho no primeiro acesso (uma vez por navegador) e volta pelo botão **Como funciona**. As janelas levam o foco para dentro ao abrir e o devolvem ao botão ao fechar; os avisos depois de uma ação recebem o foco (o leitor de tela os lê), e os de erro são alertas.
- O **painel** (por enquanto, só da administração) mostra a situação de cada plano (aprovado, pendente ou com problemas), com filtros por curso, período e docente, e um relatório por plano com o texto extraído e a resposta da IA.
- Em **Coordenação → Situação dos planos**, a coordenação escolhe o curso e o período (os planejados aparecem mesmo antes do primeiro envio) e vê cada disciplina numa **etapa**: sem docente, aguardando envio, em avaliação automática, aguardando parecer, ajustes solicitados, aprovado (falta assinar) e assinado. Os cartões de cada etapa filtram a tabela, que mostra o revisor de cada plano (com a troca) e há quantos dias ele está na mesma etapa (em destaque a partir de 7 dias, com a opção de ordenar pelos mais parados e a marca "Prazo encerrado" para quem passou da data limite sem enviar), ao lado do que mais falta nos planos e da situação por docente. O botão **Lembrar quem não enviou** abre uma janela com a mensagem padrão (curso, período e data limite), que a coordenação ajusta antes de enviar por e-mail a quem ainda não enviou o plano; a data limite fica guardada no planejamento. Ao **publicar** o período, cada docente recebe um e-mail automático com as suas disciplinas (e quem é incluído depois também). Cada plano tem o seu **histórico de avisos** ("Avisos (N)"): cada e-mail do sistema sobre a disciplina (publicação, lembretes, revisor, parecer), a quem, quando e se saiu, ficou sem servidor de e-mail ou foi desligado pela coordenação. A coordenação exporta, num zip, os PDFs **assinados** do período (a versão assinada vigente de cada plano), só dos cursos que coordena (a administração exporta de todos).
- **Limite de requisições** com o [Flask-Limiter](https://flask-limiter.readthedocs.io) (`app/limites.py`), em memória e com janela deslizante (o gunicorn roda com um só worker; com mais workers ou réplicas, use um Redis no `storage_uri`): login, vínculo e assinatura gov.br, 20 por minuto por IP; envio de planos e disparo de validação, 30 por hora por usuário; zip da coordenação, 10 por hora por usuário; PDFs da transparência, 60 por minuto por IP; páginas públicas, 120 por minuto por IP; demais rotas, 600 por minuto por usuário. Acima disso, a resposta é 429, com `Retry-After`. O IP vem do Caddy (`{client_ip}`, atrás do Traefik). `LIMITES=0` desliga, e `LIMITES_ISENTOS` (IPs ou faixas CIDR, separados por vírgula) deixa endereços de fora do limite, como um IP interno.
- Em **Meu perfil** (`/conta`, no menu do usuário), cada pessoa corrige o nome completo que o sistema mostra (o login não o sobrescreve; dá para voltar ao da conta de login), vê o e-mail, o perfil e os papéis nos cursos, vincula, desvincula e confere o nível da conta gov.br, vê as suas disciplinas por período e baixa os seus dados pessoais em JSON (LGPD).
- Em **Coordenação → Disciplinas do período**, a **coordenação do curso** planeja cada período letivo a partir da matriz do PPC (as de Ciência da Computação, de Pedagogia e do Técnico em Informática Integrado ao Ensino Médio, INFO, já vêm cadastradas, em [`app/armazenamento/ppc.py`](app/armazenamento/ppc.py), com o tipo do curso, semestral ou anual, e, para Pedagogia e INFO, a coordenação e o NDE ou NDB indicados no PPC, que recebem o papel na primeira partida, mesmo antes do primeiro acesso; nos anuais, cada fase da matriz é um ano). Na graduação, quem revisa os planos com a coordenação é o **NDE**; nos cursos integrados, o **NDB** (`ppc.NIVEIS`). O prefixo do código do SIGAA vira a sigla do curso por `ppc.SIGLAS_SIGAA` (INC0713-1 → INFO), num assistente em etapas: **período** (o próximo é sugerido), **fases** (no semestral, vêm marcadas as ímpares no 1º semestre e as pares no 2º, e dá para mudar), **disciplinas** (renomear as optativas só naquele período, abrir outra turma, tirar ou incluir avulsas), **docentes** de cada disciplina pelo e-mail institucional e **revisão**. Cada etapa salva o **rascunho**, e os docentes só veem as disciplinas depois que o coordenador confirma e **publica**. Enquanto nenhum plano foi enviado, dá para voltar a rascunho ou descartá-lo. Quem ainda não entrou no sistema vê as suas disciplinas no primeiro acesso.
- Em **Meus planos**, cada professor vê as disciplinas em que foi vinculado, separadas por período letivo (o atual e o próximo primeiro; os demais num seletor), e envia o plano de cada uma; sem disciplina vinculada, não há onde enviar. O plano fica ligado à disciplina: curso, período e docentes vêm dela, e o nome do arquivo enviado não importa. O app só confere o PDF: se o código, o período ou o docente escritos nele não baterem com a disciplina (o nome é comparado com o do cadastro, aceitando sobrenomes a mais, acentos, uma letra diferente e iniciais), o plano entra com um **aviso**, que o professor e a coordenação veem. A **coordenação, o NDE e o NDB** de cada curso revisam a avaliação da IA, e o parecer deles passa a valer; quem é docente da disciplina não revisa o plano dela, exceto o coordenador do curso.
- Em **Coordenação → Núcleo docente (NDE/NDB)**, a coordenação monta o núcleo docente que revisa os planos do curso (NDE na graduação, NDB nos integrados) pelo e-mail institucional de cada membro, mesmo de quem ainda não entrou no sistema, e pode mudá-lo a qualquer momento. Quando a IA termina de avaliar um plano enviado pelo professor, um membro é **sorteado** para revisá-lo (entre os que têm menos planos pendentes, fora os docentes da disciplina) e recebe um **e-mail** com o link do plano. Enquanto há revisor designado, só ele e a coordenação dão o parecer. O revisor trabalha na **revisão lado a lado** (`/relatorio?arquivo=…&modo=revisao`, o link dos e-mails e dos botões Revisar): o PDF fixo à esquerda e, à direita, a avaliação da IA e o parecer, com um **checklist** dos campos (os apontados pela IA vêm marcados) que insere no comentário uma linha por item. Todo dia, às 8h, o revisor recebe um **lembrete automático** dos planos que esperam o parecer dele há `REVISOR_LEMBRETE_DIAS` dias ou mais (padrão 3; de novo a cada intervalo). A cada parecer, os docentes recebem um e-mail: aprovado (assinar com o gov.br) ou com ajustes (enviar nova versão, que volta ao mesmo revisor). Em **Situação dos planos**, a coordenação vê o revisor de cada plano e pode trocá-lo; ao tirar um membro, os planos que esperavam o parecer dele são sorteados para outro. Sem membros, a coordenação recebe um aviso. Os e-mails saem pelo SMTP configurado em `SMTP_*` (ver `.env.example`); sem `SMTP_HOST`, só vão para o log. Em **Coordenação → E-mails**, a coordenação liga e desliga cada tipo de e-mail do curso (disciplinas publicadas, lembrete, plano para revisar, parecer e plano sem revisor); desligado, o fluxo continua igual e só o e-mail não sai. O lembrete aos docentes vale uma vez por dia em cada período.
- **Transparência:** os planos assinados ficam públicos em `/transparencia`, sem login, com filtros por período, curso, fase, docente e disciplina. Cada plano tem uma URL fixa, `/transparencia/<id>`, e o PDF assinado vigente fica em `/transparencia/<id>.pdf`. Enquanto o professor atualiza um plano já assinado, a versão assinada anterior continua publicada, marcada como "em atualização". Cada versão assinada também tem o seu link (`/transparencia/<id>/v<n>` e `.pdf`), marcada como substituída quando há uma mais nova. Só aparecem os nomes dos docentes, nunca os e-mails.
- Depois de aprovado na revisão, o professor **assina o plano com a conta gov.br**: em **Meus planos**, pelo botão **Assinar com gov.br** (API de Assinatura Eletrônica do gov.br, quando configurada) ou assinando em [assinador.iti.br](https://assinador.iti.br) e enviando o PDF assinado. O app confere a assinatura, que precisa ser de um certificado das autoridades em [`app/certificados/`](app/certificados/LEIA-ME.md), e se o conteúdo é o do plano aprovado. O professor pode **atualizar** o plano a qualquer momento, mesmo depois de assinado: a versão anterior (com o PDF assinado, o parecer da revisão e a avaliação da IA) fica no **histórico de versões**, e a nova passa outra vez pela avaliação, pela revisão e pela assinatura. O professor pode excluir versões do histórico (e a versão atual), menos as aprovadas na revisão e assinadas, que ficam guardadas.
- A **administração** dispara validações (também roda todo dia, às 5h), exclui PDFs sem disciplina, oculta planos do painel e gerencia usuários e papéis. Ela não envia planos: isso é dos professores.
- O aviso de **privacidade** (LGPD) e de cookies fica em `/privacidade`, que é pública e tem link no rodapé. O sistema só usa cookies necessários ao login, por isso não há banner de consentimento. Se mudar o que o sistema guarda ou os cookies que usa, atualize [`privacidade.html`](app/templates/privacidade.html).
- O acesso é feito com a conta **gov.br** ou com a conta Google institucional. Nos dois casos vale o e-mail `@ifc.edu.br`. Se a conta gov.br tem um e-mail pessoal, a pessoa entra uma vez com o Google institucional e clica em **Vincular gov.br** no cabeçalho: dali em diante o login gov.br encontra o usuário pelo CPF. O app guarda só um HMAC do CPF, feito com `SEGREDO_SESSAO`; se esse segredo mudar, os vínculos precisam ser refeitos. Quem entra pelo gov.br com o e-mail institucional verificado fica vinculado automaticamente.

Feito em Python 3.12 com Flask e gunicorn, e páginas no [Padrão Digital de Governo](https://www.gov.br/ds/). Em produção, roda em Docker atrás de Caddy e oauth2-proxy (Google); o login gov.br é feito pelo próprio app.

## Como rodar

### Na sua máquina (desenvolvimento)

Precisa do Docker. O comando abaixo sobe o app com recarga automática e login simulado, sem precisar de conta Google:

```bash
docker compose -f docker-compose.dev.yml up --build
```

Abra http://localhost:8000 e, em **Entrar**, escolha um perfil de teste (administração, coordenação, NDE, professor…).

Os e-mails do fluxo de revisão (sorteio do revisor, pareceres) não saem para a internet: ficam presos no [Mailpit](https://mailpit.axllent.org), com a caixa de entrada em http://localhost:8026 (outra porta com `DEV_MAILPIT_PORT`).

- Os dados de desenvolvimento ficam todos em `dev-dados/`, fora do git: os PDFs em `dev-dados/planos/`, os resultados em `dev-dados/resultados/` e os backups em `dev-dados/backups/`. Para usar outra pasta de PDFs, defina `DEV_PLANOS_DIR` no `.env`.
- **Assinar com gov.br** funciona sem o gov.br: no dev a assinatura é simulada (`GOVBR_ASSINATURA_AMBIENTE=simulada`), com uma autoridade de teste criada na hora. Só vale junto do login simulado; para desligar, `DEV_ASSINATURA_AMBIENTE=` (vazio).
- Sem a IA, a interface funciona, mas as validações terminam em ERRO. Para validar de verdade, suba também o Ollama, na GPU NVIDIA (`--profile ia`) ou na CPU (`--profile ia-cpu`, bem mais lento):

```bash
docker compose -f docker-compose.dev.yml --profile ia up --build
```

Na primeira vez, baixe o modelo:

```bash
docker compose -f docker-compose.dev.yml exec ollama ollama pull qwen2.5:7b
```

Para rodar os testes (precisam de um PostgreSQL, que é o serviço `postgres` do compose de desenvolvimento; cada teste usa um esquema próprio, apagado ao final):

```bash
docker compose -f docker-compose.dev.yml exec -e TEST_DATABASE_URL=postgresql://planos:planos@postgres:5432/planos app pytest -q
```

Com o relatório de cobertura (o CI exige pelo menos 90%, configurado em `.coveragerc`):

```bash
docker compose -f docker-compose.dev.yml exec -e TEST_DATABASE_URL=postgresql://planos:planos@postgres:5432/planos app pytest -q --cov --cov-report=term-missing
```

Os testes ficam em `tests/`:

- **Unitários**, sem o app nem a rede: `test_nomes.py` (conferência do nome do docente), `test_config.py`, `test_validador.py` (fila de avaliação), `test_backup_servico.py`, `test_assinatura_api.py`, além dos da extração e da avaliação (`test_extrator.py`, `test_secoes.py`, `test_regras.py`, `test_identificacao.py`, `test_csv.py`, `test_ollama.py`, `test_pipeline.py`, `test_assinatura.py`).
- **Integração**, com o app montado (`fabrica`, em `conftest.py`) e o PostgreSQL: `test_web.py` (fluxos principais), `test_rotas.py` (erros e bordas das rotas), `test_armazenamento.py` (tabelas e arquivos JSON) e `test_backup.py`.

A IA (Ollama), o gov.br e o Google nunca são chamados: os testes trocam essas chamadas por respostas falsas.

#### Banco de dados

Usuários, papéis em cursos e revisões ficam no PostgreSQL (variável `DATABASE_URL`; serviço `postgres` nos dois composes). Os demais dados continuam em arquivos.

### No servidor (produção)

A produção roda no [Dokploy](https://dokploy.com), como recurso do tipo **Docker Compose**, usando o `docker-compose.yml` da raiz. Para configurar:

1. Crie um cliente OAuth no [Google Cloud](https://console.cloud.google.com) (tipo **Aplicativo da Web**), com o URI de redirecionamento `https://SEU_DOMINIO/oauth2/callback`. Para o login gov.br, peça a integração com o Login Único com o endereço de retorno `https://SEU_DOMINIO/auth/govbr/callback`. Cadastre também a **URL de Log Out** `https://SEU_DOMINIO/auth/gov/logout` (variável `GOVBR_LOGOUT_URI`): o **Sair** de quem passou pelo gov.br (login, vínculo ou assinatura) vai ao `/logout` do Login Único, que encerra a sessão do gov.br e volta por ela à página inicial. Preencha as variáveis `GOVBR_*` e `SEGREDO_SESSAO`. Com `LOGIN_GOOGLE=0`, fica só o gov.br.
2. No Dokploy, cadastre o repositório (branch `master`, arquivo `./docker-compose.yml`) e **desligue o Autodeploy**.
3. Em **Environment**, cole o `.env.example` e preencha os valores. Cada variável está explicada nele.
4. Em **Domains**, aponte o domínio para o serviço `caddy`, porta `80`, com HTTPS.
5. Coloque em `app/certificados/` o certificado da AC Raiz do Governo Federal do Brasil v1 (veja o [LEIA-ME](app/certificados/LEIA-ME.md)). Sem ele, os planos assinados são recusados.
6. Para o botão **Assinar com gov.br**, peça ao gov.br as credenciais da **API de Assinatura Eletrônica** (separadas das do login), com o endereço de retorno `https://SEU_DOMINIO/assinatura/govbr/callback`, e preencha as variáveis `GOVBR_ASSINATURA_*` (veja o `.env.example`). Sem elas, o professor assina em assinador.iti.br e envia o PDF, como antes. Assinar exige conta gov.br **prata ou ouro**. Em homologação, a conta de teste é criada em sso.staging.acesso.gov.br, o código de SMS pode ser `12345`, e a cadeia de teste do ITI é aceita a partir da própria resposta da API; em produção, só valem os certificados de `app/certificados/`.
   Para conferir a configuração e se o servidor alcança o gov.br (sem mostrar segredos): `docker compose exec app python -m app.diagnostico_govbr`.
7. Faça o deploy do projeto do Ollama conforme [`open-webui/README.md`](./open-webui/README.md) antes do validador.

#### Assinatura gov.br em homologação

As credenciais de homologação da API de Assinatura Eletrônica chegam num arquivo `.gpg`, cifrado com a chave pública PGP enviada ao gov.br no pedido. Para usá-las:

1. Decifre o arquivo com a chave privada do par: no Kleopatra (Gpg4win), **Descriptografar/Verificar**; ou no terminal, `gpg --decrypt credenciaisHNO.txt.gpg`. Não coloque o arquivo nem o segredo no repositório.
2. Em **Environment** no Dokploy, preencha `GOVBR_ASSINATURA_CLIENT_ID` (o Client ID de homologação), `GOVBR_ASSINATURA_CLIENT_SECRET` (o segredo do arquivo), `GOVBR_ASSINATURA_AMBIENTE=homologacao` e `GOVBR_ASSINATURA_REDIRECT_URI` igual, letra por letra, ao endereço de retorno cadastrado no pedido. Faça o deploy.
   **O login gov.br também precisa estar em homologação** (`GOVBR_AMBIENTE=homologacao`, com a credencial de teste do Login Único): o app confere o nível da conta no login, e com o login em produção ele conferiria a sua conta real, enquanto a conta de teste (bronze) chegaria à autorização da assinatura. Antes de ir à autorização, o nível precisa ter sido informado pelo gov.br há no máximo 10 minutos; senão, "Assinar" passa de novo pelo Login Único.
3. Rode o diagnóstico acima. Ele acusa login e assinatura em ambientes diferentes. Os três endereços (`sso`, `cas.staging.iti.br` e `assinatura-api.staging.iti.br`) precisam responder.
4. Crie uma conta de teste em [sso.staging.acesso.gov.br](https://sso.staging.acesso.gov.br). Se o nome do certificado não for o do professor nem o de um docente do plano, a assinatura é aceita com um alerta. Em **Meus planos**, num plano aprovado, use **Assinar com gov.br**. O código do SMS pode ser `12345`.
5. Confira o PDF assinado em [validar.staging.iti.br](https://validar.staging.iti.br): as assinaturas de homologação só são reconhecidas lá (validar.iti.gov.br e h-validar.iti.gov.br não conhecem a cadeia de teste HOM). Ele e um vídeo curto do fluxo (até 4 minutos e 10 MB) são pedidos para liberar as credenciais de produção.

**Conta bronze** (roteiro da assinatura, "Orientações para homologação"): conta bronze nunca chega à tela de autorização da assinatura. O login gov.br pede os escopos `govbr_confiabilidades` e `govbr_confiabilidades_idtoken` e guarda o nível da conta (bronze, prata ou ouro) junto do vínculo gov.br; se o ID token não trouxer o nível, o app consulta a API de confiabilidades ("Verificar nível conta"). Com conta bronze, Meus planos mostra o aviso "É necessário possuir conta gov.br nível prata ou ouro para utilizar o serviço de assinatura", com o link para [confiabilidades.acesso.gov.br](https://confiabilidades.acesso.gov.br/), e a assinatura fica bloqueada; o mesmo aviso aparece na recusa do login para quem não tem acesso ao sistema. Quem entrou pelo Google (login alternativo) e clica em **Assinar com gov.br** passa antes pelo login gov.br, que informa o nível: bronze volta com o aviso, prata ou ouro segue para a autorização. Para o vídeo: mostre a URL do navegador em todas as etapas, o fluxo bronze e o prata/ouro pelos dois logins, o download do PDF assinado e o logout voltando à página inicial.

As assinaturas de homologação são de teste e não têm validade jurídica. Com as credenciais de produção, troque o cliente e o segredo e use `GOVBR_ASSINATURA_AMBIENTE=producao` (ou vazio). As assinaturas feitas em homologação continuam registradas nos planos: limpe esses dados de teste antes de abrir o sistema aos professores.

#### Ollama e acesso por outros projetos

O Ollama fica em um projeto Compose independente na pasta [`open-webui/`](./open-webui/), implantável separadamente no Dokploy apontando para este repositório GitHub e usando o arquivo `./open-webui/docker-compose.yml`. Assim, o Ollama não é reiniciado junto com o validador.

Implante primeiro esse projeto: ele cria a rede `ollama-shared` e inicia o Ollama; depois implante o validador. As variáveis do Ollama estão em [`open-webui/.env.example`](./open-webui/.env.example), e os modelos ficam no volume persistente `ollama-data`.

O serviço `app` do validador também se conecta à rede compartilhada e acessa a API em `http://ollama:11434`. O Caddy o acessa pelo alias `fabrica-planos-web-interno` na rede privada, evitando confusão com outros serviços chamados `app` na rede do Dokploy. Outros projetos na mesma máquina podem usar o Ollama anexando seus serviços à rede externa `ollama-shared`. Exemplo no Compose consumidor:

```yaml
services:
  minha-aplicacao:
    environment:
      OLLAMA_BASE_URL: http://ollama:11434
    networks:
      - validador-ia

networks:
  validador-ia:
    name: ollama-shared
    external: true
```

Essa rede dá acesso à API do Ollama sem abrir a porta `11434` para a internet. Por padrão, a porta publicada no host só aceita conexões locais. Como o Ollama não oferece autenticação, só conecte à rede serviços confiáveis. Mantenha este projeto em execução para garantir que a rede exista; outros Compose a declaram como externa e não a removem.

Os PDFs, os resultados e os backups ficam em pastas fixas do servidor (padrão `/srv/validador-planos/`), preparadas automaticamente a cada deploy.

#### Backup e restauração

O sistema faz um backup automático todo dia às `BACKUP_HORA` (padrão **3h**, antes da validação das 5h) e guarda os últimos `BACKUP_MANTER` backups automáticos (padrão **7**). Os arquivos ficam em `BACKUPS_HOST_DIR` (padrão `/srv/validador-planos/backups`) e podem ser criados, baixados, restaurados e excluídos em **Administração > Backup**.

Cada backup é um ZIP com:

- `planos/`: os PDFs da pasta de planos;
- `resultados/`: `validacao_planos.csv`, `ocultos.json`, `assinaturas.json`, o histórico das validações, os PDFs assinados e as versões anteriores dos planos (`versoes/`);
- `banco.sql`: dump de todas as tabelas do PostgreSQL (`TABELAS` em `app/banco.py`: usuários, papéis, disciplinas, revisões, pareceres, designações, e-mails, avisos e ementário), feito com `pg_dump` e restaurado com `psql`;
- `manifesto.json`: formato, data, origem e contagens do backup.

A restauração substitui **todos** os dados atuais pelos do ZIP. Antes de substituir, o próprio sistema cria um backup do estado atual, com a origem “Antes de restaurar”, então dá para desfazer. A restauração é recusada enquanto houver uma validação em andamento. Os backups manuais e os de antes de restaurar não são apagados automaticamente.

Para recomeçar os testes, **Remover todos os planos enviados**, no fim da mesma tela, apaga os PDFs da pasta de planos e tudo o que é deles, mesmo dos assinados: avaliações, pareceres e revisões, revisores designados, versões anteriores e PDFs assinados ([`app/servicos/limpeza.py`](app/servicos/limpeza.py)). As disciplinas voltam a aparecer como não enviadas; usuários, papéis, disciplinas e docentes, ementário e e-mails ficam. É preciso digitar REMOVER, e antes de apagar o sistema faz um backup com a origem “Antes de remover os planos”, que desfaz a remoção.

Backups antigos sem `banco.sql` restauram apenas os arquivos; os dados atuais do PostgreSQL não são substituídos.

O backup fica na mesma VPS: ele protege contra exclusões e erros de operação, mas não contra a perda do servidor. Copie periodicamente os arquivos de `/srv/validador-planos/backups` para outro local (outra máquina, storage externo ou cópia offline). Para restaurar sem a interface (por exemplo, com o app fora do ar), descompacte o ZIP e copie as pastas por cima dos dados:

```bash
unzip -o /srv/validador-planos/backups/AAAAMMDD-HHMMSS-manual.zip -d /tmp/restaurar
rsync -a --delete /tmp/restaurar/planos/ /srv/validador-planos/planos/
rsync -a --delete /tmp/restaurar/resultados/ /srv/validador-planos/resultados/
docker compose exec -T postgres psql -U planos -d planos -v ON_ERROR_STOP=1 --single-transaction < /tmp/restaurar/banco.sql
```

O serviço `preparar-pastas` ajusta o dono das três pastas a cada deploy. As variáveis `BACKUP_HORA`, `BACKUP_MANTER`, `BACKUP_AGENDAR` e `BACKUPS_HOST_DIR` estão explicadas no `.env.example`.

**Deploy automático:** a cada push na `master`, o GitHub Actions roda os testes e a auditoria de dependências e, se tudo passar, pede o deploy ao Dokploy. Para isso, configure em **Settings > Secrets and variables > Actions** os secrets `DOKPLOY_URL`, `DOKPLOY_API_KEY` e `DOKPLOY_COMPOSE_ID`.

## Alto contraste

Todas as páginas têm, acima do cabeçalho, uma barra de utilidades com links de acesso rápido (Extensão e Estágios, SIGAA e Portal do Campus) e o botão **Alto contraste**. Ele alterna o tema em todas as páginas: fundo preto, texto branco e realces em amarelo, como no portal do IFC. A escolha é salva em `localStorage` (chave `contraste`) e reaplicada nas próximas visitas, antes do CSS carregar, para a página não piscar no tema claro.

## Como contribuir

1. Crie uma branch a partir da `master` e rode o projeto em modo de desenvolvimento (veja acima).
2. Organização do código em `app/`:
   - `rotas/` traduz as requisições HTTP;
   - `servicos/` guarda as regras de negócio;
   - `avaliacao/` faz a extração e a avaliação dos planos;
   - `armazenamento/` grava os arquivos de resultado;
   - `paginas/`, `templates/` e `static/` montam a interface.
3. Acrescente testes em `tests/` para o que mudar e confira se todos passam (`pytest -q`).
4. Abra um pull request. O CI roda os testes, o `pip-audit`, o build da imagem e a validação dos arquivos compose; tudo precisa passar antes do merge.

## Colaboradores

- [Fábrica de Software - IFC Videira](http://github.com/FabSoftwareVideira/)
- [Fabricio Bizotto](https://github.com/fabricioifc/)
- [Vinicius Slongo](https://github.com/vslongo/)
