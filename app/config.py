import os
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import urlsplit

GOVBR_PRODUCAO = 'https://sso.acesso.gov.br'
GOVBR_HOMOLOGACAO = 'https://sso.staging.acesso.gov.br'
CERTIFICADOS_PADRAO = os.path.join(os.path.dirname(__file__), 'certificados')
# API de Assinatura Eletrônica do gov.br (ITI): servidor OAuth e API. Homologação conforme o manual de
# integração; produção a confirmar no documento das credenciais (dá para trocar pelas variáveis).
ASSINATURA_URLS = {
    'homologacao': ('https://cas.staging.iti.br/oauth2.0', 'https://assinatura-api.staging.iti.br/externo/v2'),
    'producao': ('https://cas.iti.br/oauth2.0', 'https://assinatura-api.iti.br/externo/v2'),
}


@dataclass(frozen=True)
class Config:
    planos_dir: str
    resultados_dir: str
    ollama_url: str
    modelo: str
    num_ctx: int
    hora_agendada: int
    agendar: bool
    pdf_max_mb: int = 10
    # PostgreSQL com o cadastro de usuários e as revisões (postgresql://usuario:senha@host:5432/banco).
    # Lido do ambiente na criação da Config, para os testes poderem apontar para outro banco.
    database_url: str = field(default_factory=lambda: os.environ.get('DATABASE_URL', ''))
    # Backup diário de tudo o que o app grava: os PDFs de planos_dir e o conteúdo de resultados_dir.
    # `backups_dir` vazio guarda em resultados_dir/backups (bom para testes e uso local); em produção o
    # docker-compose.yml aponta para /data/backups, num volume próprio.
    backups_dir: str = ''
    backup_hora: int = 3
    backup_manter: int = 7
    backup_agendar: bool = False
    # Login feito pelo proxy (Caddy + oauth2-proxy), que repassa o e-mail no cabeçalho X-Usuario-Email.
    # Sem exigir login (uso local, testes), todo acesso conta como administrador.
    exigir_login: bool = False
    admins: frozenset = frozenset()
    # Só em desenvolvimento: login simulado em /dev/login no lugar do Google (rotas/login_simulado.py)
    login_simulado: bool = False
    # Segredo que o Caddy põe em toda requisição (X-Planos-Proxy). Com ele, o app recusa quem chega sem passar
    # pelo Caddy: o app está também na rede do Ollama (ollama-shared), onde outros contêineres o alcançam
    # direto e poderiam forjar X-Usuario-Email. Vazio: não confere (desenvolvimento e testes).
    proxy_segredo: str = ''
    # Limite de requisições por IP e por usuário (app/limites.py); LIMITES=0 desliga
    limites: bool = True
    # IPs ou faixas (CIDR) sem limite de requisições, como um IP interno da instituição (LIMITES_ISENTOS)
    limites_isentos: tuple = ()
    email_dominio: str = 'ifc.edu.br'
    # Certificados raiz aceitos nas assinaturas dos planos (servicos/assinatura.py): por padrão os do
    # repositório, em app/certificados (a AC Raiz do Governo Federal do Brasil, do gov.br)
    certificados_dir: str = CERTIFICADOS_PADRAO
    # Login com gov.br (rotas/govbr.py), ao lado do Google (oauth2-proxy) ou no lugar dele (login_google=False).
    # Ligado quando há cliente, segredo e a chave da sessão (segredo_sessao).
    govbr_client_id: str = ''
    govbr_client_secret: str = ''
    govbr_url: str = GOVBR_PRODUCAO
    govbr_redirect_uri: str = ''
    # "URL de Log Out" cadastrada na credencial do Login Único, para onde o gov.br volta depois do /logout
    # (vazio: o endereço do pedido + /auth/gov/logout)
    govbr_logout_uri: str = ''
    segredo_sessao: str = ''
    login_google: bool = True
    oauth2_proxy_url: str = 'http://oauth2-proxy:4180'
    cookie_seguro: bool = True
    # E-mails do fluxo de revisão (servicos/correio.py). Sem smtp_host, nada é enviado (só registrado no log).
    smtp_host: str = ''
    smtp_porta: int = 587
    smtp_usuario: str = ''
    smtp_senha: str = ''
    smtp_remetente: str = ''
    smtp_seguranca: str = 'starttls'  # 'starttls', 'ssl' ou 'nenhuma'
    # Endereço público do sistema, para os links dos e-mails (ex.: https://planos.labia.ifc.edu.br)
    url_publica: str = ''
    # Lembrete automático ao revisor: plano esperando o parecer há este número de dias (de novo a cada intervalo)
    revisor_lembrete_dias: int = 3
    # Limpeza diária da caixa de avisos (o sino): lidos há mais de X dias e qualquer um com mais de Y dias
    avisos_lidos_dias: int = 180
    avisos_max_dias: int = 365
    # Assinatura do plano pela API do gov.br (servicos/assinatura_api.py): credenciais próprias, separadas
    # das do login. 'simulada' (só desenvolvimento) assina com uma AC de teste local, sem o gov.br.
    assinatura_client_id: str = ''
    assinatura_client_secret: str = ''
    assinatura_ambiente: str = 'producao'
    assinatura_oauth_url: str = ASSINATURA_URLS['producao'][0]
    assinatura_api_url: str = ASSINATURA_URLS['producao'][1]
    assinatura_redirect_uri: str = ''

    @property
    def assinatura_api_ativa(self):
        if self.assinatura_ambiente == 'simulada':  # só junto do login simulado, que só existe em desenvolvimento
            return self.login_simulado
        return bool(self.assinatura_client_id and self.assinatura_client_secret and self.segredo_sessao)

    @property
    def govbr_ativo(self):
        return bool(self.govbr_client_id and self.govbr_client_secret and self.segredo_sessao)

    @property
    def pasta_backups(self):
        """Pasta dos arquivos de backup; por padrão, dentro de resultados_dir."""
        return self.backups_dir or os.path.join(self.resultados_dir, 'backups')

    @property
    def historico_dir(self):
        return os.path.join(self.resultados_dir, 'historico')

    @property
    def csv_path(self):
        """Cópia do CSV da última validação, no caminho de sempre, para quem lê o arquivo direto."""
        return os.path.join(self.resultados_dir, 'validacao_planos.csv')


def carregar():
    return Config(
        planos_dir=os.environ.get('PLANOS_DIR', '/data/planos'),
        resultados_dir=os.environ.get('RESULTADOS_DIR', '/data/resultados'),
        ollama_url=os.environ.get('OLLAMA_URL', 'http://ollama:11434').rstrip('/'),
        modelo=os.environ.get('OLLAMA_MODEL', 'qwen2.5:7b'),
        num_ctx=int(os.environ.get('OLLAMA_NUM_CTX', '8192')),
        hora_agendada=int(os.environ.get('AGENDAMENTO_HORA', '5')),
        agendar=os.environ.get('AGENDAR', '1') == '1',
        pdf_max_mb=int(os.environ.get('PDF_MAX_MB') or '10'),
        backups_dir=(os.environ.get('BACKUPS_DIR') or '').strip(),
        backup_hora=max(0, min(23, int(os.environ.get('BACKUP_HORA') or '3'))),
        backup_manter=max(1, int(os.environ.get('BACKUP_MANTER') or '7')),
        backup_agendar=os.environ.get('BACKUP_AGENDAR', '1') == '1',
        exigir_login=os.environ.get('EXIGIR_LOGIN', '1') == '1',
        admins=frozenset(e.strip().lower() for e in os.environ.get('ADMIN_EMAILS', '').split(',') if e.strip()),
        login_simulado=os.environ.get('LOGIN_SIMULADO', '0') == '1',
        proxy_segredo=os.environ.get('PROXY_SEGREDO', '').strip(),
        limites=os.environ.get('LIMITES', '1') != '0',
        limites_isentos=_redes(os.environ.get('LIMITES_ISENTOS', '')),
        email_dominio=(os.environ.get('EMAIL_DOMINIO') or 'ifc.edu.br').strip().lower(),
        certificados_dir=os.environ.get('CERTIFICADOS_DIR') or CERTIFICADOS_PADRAO,
        govbr_client_id=os.environ.get('GOVBR_CLIENT_ID', '').strip(),
        govbr_client_secret=os.environ.get('GOVBR_CLIENT_SECRET', '').strip(),
        # GOVBR_AMBIENTE=homologacao usa o ambiente de testes do gov.br (credenciais de homologação)
        govbr_url=GOVBR_HOMOLOGACAO if _ambiente(os.environ.get('GOVBR_AMBIENTE')) == 'homologacao'
        else GOVBR_PRODUCAO,
        govbr_redirect_uri=os.environ.get('GOVBR_REDIRECT_URI', '').strip(),
        govbr_logout_uri=os.environ.get('GOVBR_LOGOUT_URI', '').strip(),
        segredo_sessao=os.environ.get('SEGREDO_SESSAO', '').strip(),
        login_google=os.environ.get('LOGIN_GOOGLE', '1') == '1',
        oauth2_proxy_url=(os.environ.get('OAUTH2_PROXY_URL') or 'http://oauth2-proxy:4180').rstrip('/'),
        cookie_seguro=os.environ.get('COOKIE_SECURE', 'true').lower() != 'false',
        smtp_host=os.environ.get('SMTP_HOST', '').strip(),
        smtp_porta=int(os.environ.get('SMTP_PORTA') or '587'),
        smtp_usuario=os.environ.get('SMTP_USUARIO', '').strip(),
        smtp_senha=os.environ.get('SMTP_SENHA', ''),
        smtp_remetente=os.environ.get('SMTP_REMETENTE', '').strip(),
        smtp_seguranca=(os.environ.get('SMTP_SEGURANCA') or 'starttls').strip().lower(),
        url_publica=os.environ.get('URL_PUBLICA', '').strip().rstrip('/'),
        revisor_lembrete_dias=max(1, int(os.environ.get('REVISOR_LEMBRETE_DIAS') or '3')),
        avisos_lidos_dias=max(1, int(os.environ.get('AVISOS_LIDOS_DIAS') or '180')),
        avisos_max_dias=max(1, int(os.environ.get('AVISOS_MAX_DIAS') or '365')),
        **_assinatura(),
    )


def _assinatura():
    """Configuração da API de assinatura. O ambiente segue o do login (GOVBR_AMBIENTE) se
    GOVBR_ASSINATURA_AMBIENTE não for dado; as URLs têm padrão por ambiente."""
    ambiente = _ambiente(os.environ.get('GOVBR_ASSINATURA_AMBIENTE') or os.environ.get('GOVBR_AMBIENTE') or 'producao')
    if ambiente not in ('homologacao', 'producao', 'simulada'):
        ambiente = 'producao'
    oauth, api = ASSINATURA_URLS.get(ambiente, ASSINATURA_URLS['producao'])
    return {
        'assinatura_client_id': os.environ.get('GOVBR_ASSINATURA_CLIENT_ID', '').strip(),
        'assinatura_client_secret': os.environ.get('GOVBR_ASSINATURA_CLIENT_SECRET', '').strip(),
        'assinatura_ambiente': ambiente,
        'assinatura_oauth_url': _url(os.environ.get('GOVBR_ASSINATURA_OAUTH_URL'), oauth),
        'assinatura_api_url': _url(os.environ.get('GOVBR_ASSINATURA_API_URL'), api),
        'assinatura_redirect_uri': os.environ.get('GOVBR_ASSINATURA_REDIRECT_URI', '').strip(),
    }


def _url(valor, padrao):
    """Endereço da variável, ou o padrão se vazia. Aceita só o host ("cas.staging.iti.br"): sem esquema, vale
    https; sem caminho num host do ITI, o caminho dele (/oauth2.0, /externo/v2)."""
    valor = (valor or '').strip().rstrip('/')
    if not valor:
        return padrao
    if '://' not in valor:
        valor = 'https://' + valor
    if not urlsplit(valor).path:
        caminhos = {urlsplit(u).netloc: urlsplit(u).path for par in ASSINATURA_URLS.values() for u in par}
        valor += caminhos.get(urlsplit(valor).netloc, '')
    return valor


def _ambiente(valor):
    """Nome do ambiente sem acentos nem maiúsculas ("Homologação" = "homologacao")."""
    valor = unicodedata.normalize('NFKD', (valor or '').strip().lower())
    return valor.encode('ascii', 'ignore').decode()


def _redes(texto):
    """IPs e faixas CIDR separados por vírgula ('10.0.0.5, 192.168.10.0/24'); os inválidos são ignorados, com
    aviso no log."""
    import ipaddress
    import logging
    redes = []
    for item in (t.strip() for t in (texto or '').split(',')):
        if not item:
            continue
        try:
            redes.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            logging.getLogger(__name__).warning('LIMITES_ISENTOS: endereço inválido ignorado: %s', item)
    return tuple(redes)
