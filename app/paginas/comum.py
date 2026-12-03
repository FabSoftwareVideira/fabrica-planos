import hashlib
import os
from datetime import datetime

from flask import current_app, url_for
from markupsafe import Markup, escape

from .. import versao

# Funções disponíveis em todos os templates (registradas em app/fabrica.py).
CORES = {
    'OK': '#168821',
    'INCOMPLETO': '#a15c00',
    'PENDENTE': '#a15c00',
}


def cor(status):
    return CORES.get(status, '#c51d1d')


def data_br(iso):
    try:
        formato = '%d/%m/%Y' if len(iso) == 10 else '%d/%m/%Y %H:%M'  # só a data (ex.: prazo de envio)
        return datetime.fromisoformat(iso).strftime(formato)
    except (TypeError, ValueError):
        return '—'


_versoes = {}


def estatico(arquivo):
    """URL de um arquivo de app/static com a versão (hash do conteúdo) no endereço: depois de um deploy
    o navegador baixa o CSS/JS novo em vez de usar o que estava em cache."""
    if arquivo not in _versoes:
        with open(os.path.join(current_app.static_folder, arquivo), 'rb') as f:
            _versoes[arquivo] = hashlib.sha1(f.read()).hexdigest()[:10]
    return url_for('static', filename=arquivo, v=_versoes[arquivo])


def logo_ifc():
    """URL do logotipo do IFC, se o arquivo estiver em static/img (SVG de preferência); vazio sem ele."""
    for nome in ('img/logo-ifc.svg', 'img/logo-ifc.png', 'img/logo-ifc-videira.png'):
        if os.path.exists(os.path.join(current_app.static_folder, nome)):
            return estatico(nome)
    return ''


def _usuario():
    # Importado aqui: rotas.comum depende do Flask montado, e as rotas importam este pacote
    from ..rotas.comum import cursos_coordenados, eh_admin, email, nome_exibido, servicos
    usuario = email()
    nome_usuario = nome_exibido()  # o escolhido em Meu perfil ou o da conta de login
    admin = bool(usuario) and eh_admin()
    # Conta gov.br: o cabeçalho oferece vincular (para entrar pelo gov.br com e-mail pessoal) ou desvincular
    govbr = None
    if usuario and servicos().cfg.govbr_ativo:
        try:
            govbr = servicos().usuarios.tem_govbr(usuario)
        except Exception:
            govbr = None
    # acesso_admin: vê o Painel (por enquanto só da administração); sem login exigido (uso local), todo acesso
    # Sino do cabeçalho: os avisos mais recentes da pessoa e quantos ainda não foram lidos
    caixa = servicos().caixa
    try:
        avisos_recentes = caixa.da_pessoa(usuario, limite=8) if usuario and caixa else []
        avisos_nao_lidos = caixa.nao_lidos(usuario) if usuario and caixa else 0
    except Exception:
        avisos_recentes, avisos_nao_lidos = [], 0
    return {'avisos_recentes': avisos_recentes, 'avisos_nao_lidos': avisos_nao_lidos,
            'usuario_email': usuario, 'usuario_nome': nome_usuario, 'usuario_admin': admin, 'acesso_admin': eh_admin(),
            'usuario_coordenacao': admin or bool(cursos_coordenados()),
            'login_simulado': servicos().cfg.login_simulado, 'usuario_govbr': govbr}


def ano_atual():
    return datetime.now().year


def rotulo_fase(fase, tipo='semestral'):
    """'1ª fase' (semestral) ou '1º ano' (anual: nos cursos integrados, cada fase da matriz é um ano)."""
    if not fase:
        return 'Avulsas (sem ano)' if tipo == 'anual' else 'Avulsas (sem fase)'
    return f'{fase}º ano' if tipo == 'anual' else f'{fase}ª fase'


# Glossário da ajuda contextual: o "?" ao lado dos termos (ajuda('chave') nos templates)
GLOSSARIO = {
    'nucleo': ('Núcleo docente (NDE/NDB)',
               'Grupo de professores que revisa os planos de ensino do curso: o NDE (Núcleo Docente Estruturante) nos '
               'cursos de graduação e o NDB (Núcleo Docente Básico) nos cursos técnicos integrados. Cada plano é '
               'sorteado para um membro, que dá o parecer.'),
    'status_ia': ('Avaliação automática (IA)',
                  'A IA confere cada seção do plano: OK (atende), PENDENTE ou INCOMPLETO (falta algo), REPROVADO ou '
                  'AUSENTE (seção sem conteúdo) e ERRO (não foi possível avaliar). É só uma triagem: quem decide é o '
                  'parecer do núcleo docente.'),
    'nivel_govbr': ('Nível da conta gov.br',
                    'A conta gov.br é bronze, prata ou ouro, conforme a forma como a identidade foi validada. Para assinar '
                    'documentos, é preciso prata ou ouro. Dá para subir de nível em confiabilidades.acesso.gov.br, por '
                    'exemplo validando pelo aplicativo do banco ou pela biometria.'),
    'parecer': ('Parecer',
                'A decisão do revisor do núcleo docente sobre o plano: Aprovado (o docente assina com o gov.br), Ajustes '
                'necessários (o docente corrige e envia uma nova versão) ou Reprovado.'),
    'etapas': ('Etapas do plano',
               'Envio do PDF, avaliação automática, revisão do núcleo docente, aprovação e assinatura com o gov.br. Com '
               'ajustes pedidos, o plano volta ao docente, que envia uma nova versão.'),
    'versao': ('Versão do plano',
               'Cada PDF enviado é uma nova versão. As anteriores ficam no histórico, com o parecer e a assinatura que '
               'tiveram; as aprovadas e assinadas não podem ser excluídas.'),
}


def ajuda(chave):
    """Botão "?" com a explicação do termo (abre e fecha com o clique ou o teclado; static/js/ajuda.js). Sem
    JavaScript, a explicação fica no title."""
    titulo, texto = GLOSSARIO[chave]
    id_ = f'ajuda-{chave}-{os.urandom(3).hex()}'
    return Markup(
        f'<span class="ajuda-termo"><button type="button" class="ajuda-botao" aria-expanded="false" '
        f'aria-controls="{id_}" aria-label="O que é: {escape(titulo)}" title="{escape(texto)}">?</button>'
        f'<span class="ajuda-balao" id="{id_}" role="note" hidden><strong>{escape(titulo)}</strong> {escape(texto)}</span></span>')


def registrar(app):
    app.jinja_env.globals.update(cor=cor, estatico=estatico, ano_atual=ano_atual, logo_ifc=logo_ifc,
                            versao_sistema=versao.atual, rotulo_fase=rotulo_fase, ajuda=ajuda)
    app.context_processor(_usuario)
    app.jinja_env.filters['data_br'] = data_br
    # Sem espaços e quebras sobrando em volta dos blocos {% ... %}
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True
