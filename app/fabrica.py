import logging
import os
from dataclasses import dataclass

from flask import Flask

from . import rotas
from .paginas import comum as paginas
from .armazenamento.caixa_avisos import CaixaAvisos
from .armazenamento.config_emails import ConfigEmails
from .armazenamento.designacoes import Designacoes
from .armazenamento.ementario import Ementario
from .armazenamento.notificacoes import Notificacoes
from .armazenamento.ofertas import Ofertas
from .armazenamento.pareceres import Pareceres
from .armazenamento.revisoes import Revisoes
from .armazenamento.versoes import Versoes
from .armazenamento.usuarios import Usuarios
from .banco import Banco
from . import limites, versao
from .config import Config, carregar
from .servicos.assinatura import Assinaturas
from .servicos.avisos import Avisos
from .servicos.backup import Backup
from .servicos.colegiado import Colegiado
from .servicos.correio import Correio
from .servicos.disciplinas import Disciplinas
from .servicos.ementario import EmentarioPPC
from .avaliacao import ppc_comparar
from .servicos.limpeza import LimpezaPlanos
from .servicos.planos import PastaDePlanos
from .servicos.revisao import Revisao
from .servicos.transparencia import Transparencia
from .servicos.validador import Validador


@dataclass(frozen=True)
class Servicos:
    """Dependências compartilhadas pelas rotas (ver rotas/comum.py: servicos())."""
    cfg: Config
    validador: Validador
    planos: PastaDePlanos
    usuarios: Usuarios
    revisao: Revisao
    assinaturas: Assinaturas
    backup: Backup
    disciplinas: Disciplinas
    transparencia: Transparencia = None
    colegiado: Colegiado = None
    avisos: Avisos = None
    config_emails: ConfigEmails = None
    notificacoes: Notificacoes = None
    caixa: CaixaAvisos = None
    ementario: EmentarioPPC = None
    limpeza: LimpezaPlanos = None


def criar_app(cfg=None, executar=None):
    """Monta a aplicação: configuração, serviços e rotas. `executar` troca o modo de rodar as
    avaliações (padrão: numa thread; os testes passam uma função que roda na hora)."""
    cfg = cfg or carregar()
    validador = Validador(cfg, executar) if executar else Validador(cfg)
    app = Flask(__name__)
    app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024  # soma dos PDFs de um envio
    banco = Banco(cfg.database_url)
    os.makedirs(cfg.resultados_dir, exist_ok=True)
    usuarios = Usuarios(banco)
    # Disciplinas de cada semestre: cada plano é de uma oferta, que diz o curso, o período e os docentes
    disciplinas = Disciplinas(cfg, Ofertas(banco), usuarios)
    revisoes = Revisoes(banco)  # excluir um plano também apaga a revisão dele
    revisao = Revisao(cfg, revisoes, usuarios, disciplinas)
    assinaturas = Assinaturas(cfg, revisao, disciplinas)
    backup = Backup(cfg, validador, banco)
    # Atualizar um plano (mesmo assinado) guarda a versão anterior no histórico
    versoes = Versoes(banco, cfg.resultados_dir)
    planos = PastaDePlanos(cfg, validador, revisoes, assinaturas, disciplinas, versoes)
    # Transparência: os planos assinados, públicos
    transparencia = Transparencia(cfg, disciplinas.ofertas, usuarios, assinaturas, versoes)
    # Colegiado (NDE/NDB): sorteio do revisor quando a IA avalia um plano e os e-mails do fluxo de revisão
    designacoes = Designacoes(banco)
    pareceres = Pareceres(banco)  # histórico de todos os pareceres, por plano e versão
    correio = Correio(cfg)
    config_emails = ConfigEmails(banco)  # a coordenação liga e desliga cada tipo de e-mail do curso
    notificacoes = Notificacoes(banco)  # histórico de avisos de cada plano
    caixa = CaixaAvisos(banco)  # avisos de cada pessoa dentro do sistema (o sino do cabeçalho)
    colegiado = Colegiado(cfg, usuarios, disciplinas, revisao, designacoes, correio, pareceres=pareceres,
                          config_emails=config_emails, notificacoes=notificacoes, caixa=caixa)
    avisos = Avisos(cfg, disciplinas, usuarios, correio, config_emails, notificacoes, caixa)  # e-mails aos docentes: publicação e lembrete
    validador.ao_avaliar = colegiado.plano_avaliado
    # Ementário do PPC de cada curso, mantido pela coordenação: a avaliação compara os planos com ele
    ementario_banco = Ementario(banco)
    ementario = EmentarioPPC(cfg, ementario_banco, disciplinas.ofertas, executar)
    ppc_comparar.FONTE = ementario_banco.do_curso
    revisao.revisor_designado = colegiado.revisor_designado
    # Depois de restaurar um backup, as tabelas voltam como estavam nele: reaplica esquemas e migrações
    backup.ao_restaurar = [usuarios.preparar_esquema, disciplinas.ofertas.preparar_esquema,
                           revisoes.preparar_esquema, versoes.preparar_esquema, designacoes.preparar_esquema,
                           pareceres.preparar_esquema, config_emails.preparar_esquema,
                           notificacoes.preparar_esquema, caixa.preparar_esquema,
                           ementario_banco.preparar_esquema]
    app.extensions['servicos'] = Servicos(cfg, validador, planos, usuarios, revisao, assinaturas, backup, disciplinas,
                                          transparencia, colegiado, avisos, config_emails, notificacoes, caixa,
                                          ementario, LimpezaPlanos(cfg, banco, validador, backup))
    limites.iniciar(app, cfg.limites)  # limite de requisições (Flask-Limiter, app/limites.py)
    paginas.registrar(app)
    rotas.registrar(app)
    if cfg.login_simulado:  # só em desenvolvimento (docker-compose.dev.yml)
        from .rotas import login_simulado
        app.wsgi_app = login_simulado.Middleware(app.wsgi_app)
        app.register_blueprint(login_simulado.bp)
        logging.getLogger(__name__).warning('LOGIN SIMULADO ATIVO (/dev/login): use só em desenvolvimento')
    if cfg.exigir_login and not cfg.login_simulado and not cfg.proxy_segredo:
        logging.getLogger(__name__).warning('PROXY_SEGREDO vazio: o app aceita X-Usuario-Email de quem o alcançar '
                                            'sem passar pelo Caddy (defina-o no .env)')
    v = versao.atual()
    logging.getLogger(__name__).info('Versão %s (commit %s, build %s)', v['rotulo'], v['commit'] or '?', v['build'] or '?')
    validador.preparar_historico()
    if cfg.agendar:
        validador.iniciar_agendador()
        colegiado.iniciar_agendador()  # lembrete diário (8h) ao revisor de plano parado
    if cfg.backup_agendar:
        backup.iniciar_agendador()
    return app
