import os
import re
import tempfile
import unicodedata
import zipfile
from urllib.parse import urlencode

from flask import Blueprint, redirect, render_template, request, send_file

from ..armazenamento.usuarios import PAPEIS_CURSO
from ..paginas import coordenacao
from ..paginas import meus_planos
from ..armazenamento.config_emails import TIPOS as TIPOS_EMAIL
from ..servicos.avisos import CAMPOS_LEMBRETE, Invalido as AvisoInvalido, LembreteJaEnviado
from ..servicos.colegiado import Invalido
from .comum import cursos_coordenados, eh_admin, email, mesma_origem, servicos, texto
from .painel import dados_da_validacao, revisaveis
from ..limites import EXPORTACAO

# Visão da coordenação: situação dos planos de cada curso. O coordenador vê os cursos que coordena (papel
# dado em Administração → Usuários); a administração vê todos os cursos da validação atual.
bp = Blueprint('coordenacao', __name__)


@bp.get('/coordenacao')
def pagina():
    admin = eh_admin()
    meus = cursos_coordenados()
    if not admin and not meus:
        return redirect('/meus-planos')
    s = servicos()
    execucao, linhas, idents, docentes_pdf, revisoes = dados_da_validacao()
    conhecidos = s.planos.cursos()
    # Cursos: os que a pessoa coordena; a administração vê todos os que têm disciplinas ou planos
    siglas = (sorted({i['sigla_curso'] for i in idents.values() if i} | set(meus)
                     | {p['curso'] for p in s.disciplinas.ofertas.planejamentos()}) if admin else meus)
    cursos = {sigla: conhecidos.get(sigla, sigla) for sigla in siglas}
    ctx = {'cursos': list(cursos.items()), 'curso': '', 'nome_curso': '', 'periodos': [], 'periodo': '',
           'planos': [], 'total': 0, 'meta': execucao.meta() if execucao else {},
           'aviso': _aviso(request.args.get('aviso', ''), request.args.get('n', ''))}
    if not cursos:
        return render_template('coordenacao.html', **ctx)
    curso = request.args.get('curso', '')
    curso = curso if curso in cursos else next(iter(cursos))
    ctx.update(curso=curso, nome_curso=cursos[curso])

    # Períodos: os planejados (mesmo sem nenhum plano ainda) e os dos planos antigos, sem disciplina
    planejamentos = {p['periodo']: p for p in s.disciplinas.planejamentos(curso)}
    periodos = set(planejamentos) | {i['periodo'] for i in idents.values() if i and i['sigla_curso'] == curso
                                     and i.get('periodo')}
    ordenados = sorted(periodos, key=lambda p: (p.split('.')[0], p.split('.')[1] if '.' in p else '0'), reverse=True)
    destaques = meus_planos.periodos_em_destaque()
    periodo = request.args.get('periodo', '')
    if periodo not in periodos:
        periodo = next((p for p in ordenados if destaques.get(p) == 'Atual'), ordenados[0] if ordenados else '')
    ctx['periodos'] = [(p, s.avisos._titulo(curso, p)[1]
                        + (' (atual)' if destaques.get(p) == 'Atual' else '')
                        + (' · rascunho' if planejamentos.get(p, {}).get('situacao') == 'rascunho' else ''))
                       for p in ordenados]
    ctx.update(periodo=periodo, planejamento=planejamentos.get(periodo),
               titulo_periodo=s.avisos._titulo(curso, periodo)[1] if periodo else '')

    # Uma linha por disciplina do período (e pelos planos antigos, sem disciplina, do mesmo período)
    pode = _pode_gerenciar(curso)
    linhas_por = {l.get('Arquivo'): l for l in linhas}
    revisaveis_ = revisaveis(idents)
    designacoes = s.colegiado.designacoes.todas(curso)
    membros = {m['email']: m for m in s.colegiado.membros(curso)}
    status = s.validador.status()
    na_ia = set(status.get('fila') or []) | ({status['unico']} if status.get('rodando') and status.get('unico') else set())
    ofertas = s.disciplinas.ofertas.listar(curso=curso, periodo=periodo) if periodo else []
    nomes = {n['email']: n['nome'] for n in s.disciplinas.nomes({e for o in ofertas for e in o['docentes']})}
    avisos = s.notificacoes.de_ofertas([o['id'] for o in ofertas]) if s.notificacoes else {}
    planos = []
    plan = planejamentos.get(periodo) or {}
    publicado_em, prazo_periodo = plan.get('publicado_em') or '', plan.get('prazo') or ''

    def revisor(d):
        if not d:
            return ''
        return membros[d['revisor_email']]['nome'] if d['revisor_email'] in membros else d['revisor_email']

    for o in ofertas:
        arquivo = o['arquivo']
        tem_pdf = bool(arquivo) and s.planos.existe(arquivo)
        rev = revisoes.get(arquivo) if tem_pdf else None
        assinatura = (rev or {}).get('assinatura')
        linha = linhas_por.get(arquivo) if tem_pdf else None
        d = designacoes.get(arquivo) if tem_pdf else None
        etapa = coordenacao.etapa(bool(o['docentes']), tem_pdf, arquivo in na_ia, linha, rev, assinatura)
        # Desde quando está na etapa: publicação (sem envio), envio (IA), aviso ao revisor (parecer) ou parecer
        desde = {'sem_docente': publicado_em, 'aguardando_envio': publicado_em, 'na_ia': o.get('enviado_em'),
                 'aguardando_revisao': (d or {}).get('avisado_em') or o.get('enviado_em'),
                 'ajustes': (rev or {}).get('revisado_em'), 'aprovado': (rev or {}).get('revisado_em')}.get(etapa) or ''
        planos.append(coordenacao.linha_plano(
            arquivo=arquivo, disciplina=f"{o['nome']} · Turma {o['turma']}", codigo=o['codigo'], fase=o['fase'],
            docentes=[nomes.get(e, e) for e in o['docentes']],
            etapa_=etapa, linha=linha, revisao=rev, assinatura=assinatura, designacao=d, revisor_nome=revisor(d),
            revisavel=arquivo in revisaveis_, desde=desde, prazo=prazo_periodo, avisos=avisos.get(o['id'], ())))
    com_oferta = {o['arquivo'] for o in ofertas}
    for nome, ident in idents.items():  # planos antigos, enviados sem disciplina
        if ident and ident['sigla_curso'] == curso and ident.get('periodo') == periodo and nome not in com_oferta \
                and not s.disciplinas.do_arquivo(nome):
            rev, linha = revisoes.get(nome), linhas_por.get(nome)
            d = designacoes.get(nome)
            planos.append(coordenacao.linha_plano(
                arquivo=nome, disciplina=ident['disciplina'] + (' · Turma ' + ident['turma'] if ident['turma'] else ''),
                codigo=ident['codigo'], fase=None, docentes=list(docentes_pdf.get(nome) or []),
                etapa_=coordenacao.etapa(True, True, nome in na_ia, linha, rev, (rev or {}).get('assinatura')),
                linha=linha, revisao=rev, assinatura=(rev or {}).get('assinatura'), designacao=d,
                revisor_nome=revisor(d), revisavel=nome in revisaveis_, desde=(rev or {}).get('revisado_em') or ''))
    filtro = request.args.get('etapa', '')
    ctx.update(coordenacao.resumo(planos, filtro if filtro in coordenacao.ROTULOS else '',
                                  'parado' if request.args.get('ordem') == 'parado' else ''))
    ctx['url_zip'], ctx['n_assinados'] = _zip_assinados(curso, periodo)

    # Quem coordena: troca de revisor, lembrete aos docentes e primeiros passos
    ctx.update(pode_designar=pode, membros=membros, designacoes=designacoes)
    ctx['candidatos'] = ({p['arquivo']: s.colegiado.candidatos(p['arquivo'], curso)
                          for p in ctx['planos'] if p['arquivo'] and p['etapa'] in ('na_ia', 'aguardando_revisao', 'ajustes')}
                         if pode else {})
    if pode:
        colegiado_rotulo = ' / '.join(PAPEIS_CURSO[p] for p in s.colegiado.papeis(curso))
        ctx.update(colegiado_rotulo=colegiado_rotulo, n_membros=len(membros),
                   passos=coordenacao.primeiros_passos(curso, s.disciplinas.tipo(curso), colegiado_rotulo, len(membros),
                                                       s.disciplinas.planejamentos(curso)))
        sem_plano = s.avisos.sem_plano(curso, periodo) if periodo else {}
        prazo = (ctx['planejamento'] or {}).get('prazo') or ''
        assunto, mensagem = s.avisos.mensagem_padrao(curso, periodo, prazo) if periodo else ('', '')
        ctx['lembrete'] = {'destinatarios': [{'nome': nomes.get(e, e), 'disciplinas': [o['nome'] for o in os_]}
                                             for e, os_ in sorted(sem_plano.items(), key=lambda par: nomes.get(par[0], par[0]))],
                           'prazo': prazo, 'assunto': assunto, 'mensagem': mensagem,
                           'campos': ', '.join(CAMPOS_LEMBRETE),
                           # Desligado pela coordenação, ou já enviado hoje (no máximo um por dia)
                           'desligado': not s.config_emails.ativo(curso, 'lembrete'),
                           'hoje': s.config_emails.lembrete_hoje(curso, periodo) if periodo else None,
                           'ultimo': s.config_emails.ultimo_lembrete(curso, periodo) if periodo else None}
    return render_template('coordenacao.html', **ctx)


def _aviso(chave, n):
    if chave == 'lembrete':
        return ('success', 'paper-plane', f'Lembrete enviado a {n} docente(s), por e-mail e no sistema.')
    if chave == 'lembrete_sistema':
        return ('success', 'bell', f'Lembrete enviado a {n} docente(s) no sistema (o sino do cabeçalho); '
                                   'o e-mail de lembrete está desligado.')
    return AVISOS.get(chave)


@bp.post('/coordenacao/lembrete')
def lembrete():
    """A coordenação lembra, por e-mail, os docentes que ainda não enviaram o plano do período."""
    if not mesma_origem():
        return texto('Origem inválida', 403)
    curso, periodo = request.form.get('curso', ''), request.form.get('periodo', '')
    if not _pode_gerenciar(curso):
        return texto('Só a coordenação do curso (ou a administração) envia o lembrete.', 403)
    voltar = {'curso': curso, 'periodo': periodo}
    try:
        n = servicos().avisos.lembrar(curso, periodo, request.form.get('assunto'), request.form.get('mensagem'),
                                      request.form.get('prazo', ''), email() or 'coordenação')
        voltar.update(aviso='lembrete' if servicos().config_emails.ativo(curso, 'lembrete') else 'lembrete_sistema', n=n)
    except LembreteJaEnviado:
        voltar['aviso'] = 'lembrete_hoje'
    except AvisoInvalido:
        voltar['aviso'] = 'lembrete_invalido'
    return redirect(f'/coordenacao?{urlencode(voltar)}', 303)


AVISOS = {
    'revisor': ('success', 'check-circle', 'Revisor designado; ele recebeu um e-mail com o plano para revisar.'),
    'revisor_invalido': ('danger', 'times-circle', 'Escolha um membro do núcleo docente que não seja docente da disciplina.'),
    'adicionado': ('success', 'check-circle', 'Membro incluído no núcleo docente.'),
    'ja_membro': ('info', 'info-circle', 'Esse e-mail já faz parte do núcleo docente.'),
    'removido': ('success', 'check-circle', 'Membro retirado. Os planos que ele ainda não tinha começado a avaliar foram '
                                            'sorteados para outro membro; os que ele já começou continuam com ele até a '
                                            'aprovação (você pode trocar o revisor em Situação dos planos).'),
    'invalido': ('danger', 'times-circle', 'E-mail inválido: use o e-mail institucional.'),
    'lembrete_invalido': ('danger', 'times-circle', 'Lembrete não enviado: preencha o assunto, a mensagem e uma data limite válida.'),
    'lembrete_hoje': ('warning', 'exclamation-triangle', 'Lembrete não enviado: já houve um lembrete hoje neste período (o limite é um por dia).'),
    'emails': ('success', 'check-circle', 'Configuração de e-mails do curso salva.'),
}


def _pode_gerenciar(curso):
    """Montar o colegiado e escolher revisores: a coordenação do curso ou a administração."""
    return eh_admin() or curso in cursos_coordenados()


def _cursos_gerenciaveis():
    conhecidos = servicos().planos.cursos()
    siglas = sorted(conhecidos) if eh_admin() else cursos_coordenados()
    return {s: conhecidos.get(s, s) for s in siglas}


@bp.get('/coordenacao/colegiado')
def colegiado():
    """Membros do NDE (graduação) ou do NDB (integrados) de cada curso, que a coordenação monta pelo e-mail."""
    cursos = _cursos_gerenciaveis()
    if not cursos:
        return redirect('/meus-planos')
    curso = request.args.get('curso', '')
    curso = curso if curso in cursos else next(iter(cursos))
    s = servicos()
    papeis = s.colegiado.papeis(curso)
    membros = s.colegiado.membros(curso)
    # Autocompletar: quem já usa o sistema ou é docente de alguma disciplina, fora os membros atuais
    ja = {m['email'] for m in membros}
    sugestoes = [p for p in s.usuarios.sugestoes()
                 if p['email'] not in ja and p['email'].endswith('@' + s.cfg.email_dominio)]
    return render_template('coordenacao_colegiado.html', cursos=list(cursos.items()), curso=curso,
                           nome_curso=cursos[curso], membros=membros, papeis=papeis, sugestoes=sugestoes,
                           rotulos={p: PAPEIS_CURSO[p] for p in papeis}, dominio=s.cfg.email_dominio,
                           aviso=AVISOS.get(request.args.get('aviso', '')))


@bp.post('/coordenacao/colegiado')
def alterar_colegiado():
    curso = request.form.get('curso', '')
    if not mesma_origem():
        return texto('Origem inválida', 403)
    if not _pode_gerenciar(curso):
        return texto('Só a coordenação do curso (ou a administração) monta o núcleo docente dele.', 403)
    c = servicos().colegiado
    papel = request.form.get('papel') or None
    try:
        if request.form.get('acao') == 'remover':
            c.remover_membro(curso, (request.form.get('email') or '').strip().lower(), papel or '', email())
            aviso = 'removido'
        else:
            aviso = 'adicionado' if c.adicionar_membro(curso, request.form.get('email'), papel) else 'ja_membro'
    except Invalido:
        aviso = 'invalido'
    return redirect(f'/coordenacao/colegiado?{urlencode({"curso": curso, "aviso": aviso})}', 303)


@bp.post('/coordenacao/revisor')
def designar_revisor():
    """A coordenação escolhe (ou troca) o membro do colegiado que revisa o plano."""
    if not mesma_origem():
        return texto('Origem inválida', 403)
    s = servicos()
    arquivo = request.form.get('arquivo', '')
    oferta = s.disciplinas.do_arquivo(arquivo)
    if not oferta or not _pode_gerenciar(oferta['curso']):
        return texto('Só a coordenação do curso (ou a administração) escolhe o revisor dos planos dele.', 403)
    try:
        s.colegiado.designar(arquivo, request.form.get('revisor'), email() or 'coordenação')
        aviso = 'revisor'
    except Invalido:
        aviso = 'revisor_invalido'
    voltar = {'curso': oferta['curso'], 'periodo': request.form.get('periodo', ''), 'aviso': aviso}
    return redirect(f'/coordenacao?{urlencode(voltar)}#planos', 303)


def _pode_exportar(curso):
    """O zip de um curso: só quem o coordena (ou a administração)."""
    return eh_admin() or curso in cursos_coordenados()


def _zip_assinados(curso, periodo):
    """(endereço do zip, quantos planos assinados) do curso e período ('' = todos os períodos)."""
    if not _pode_exportar(curso):
        return '', 0
    planos, _ = servicos().transparencia.listar(periodo=periodo, curso=curso)
    if not planos:
        return '', 0
    return '/coordenacao/assinados.zip?' + urlencode({'curso': curso, 'periodo': periodo}), len(planos)


def _slug(texto_):
    sem_acento = unicodedata.normalize('NFKD', texto_ or '').encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', '-', sem_acento.lower()).strip('-')[:60]


@bp.get('/coordenacao/assinados.zip')
@EXPORTACAO
def zip_assinados():
    """Zip com os PDFs assinados (a versão assinada vigente de cada plano, a mesma da transparência) do curso
    e do período (vazio: todos). Só para quem coordena o curso, ou para a administração."""
    curso = (request.args.get('curso') or '').strip()
    periodo = (request.args.get('periodo') or '').strip()
    if not curso or not _pode_exportar(curso):
        return texto('Só a coordenação do curso (ou a administração) exporta os planos assinados dele.', 403)
    t = servicos().transparencia
    planos, _ = t.listar(periodo=periodo, curso=curso)
    if not planos:
        return texto('Nenhum plano assinado nesse curso e período.', 404)
    arquivo = tempfile.SpooledTemporaryFile(max_size=50 * 1024 * 1024)
    with zipfile.ZipFile(arquivo, 'w', zipfile.ZIP_STORED) as zip_:  # PDFs já são comprimidos
        for p in planos:
            caminho = t.caminho_pdf(p, p['versao'])
            if caminho and os.path.isfile(caminho):
                nome = (f"{p['periodo']}-{p['codigo'] or 'sem-codigo'}-T{p['turma']}-{_slug(p['disciplina'])}"
                        f"-v{p['versao']}-assinado.pdf")
                zip_.write(caminho, nome)
    arquivo.seek(0)
    return send_file(arquivo, mimetype='application/zip', as_attachment=True,
                     download_name=f"planos-assinados-{_slug(curso)}-{periodo or 'todos'}.zip")


@bp.get('/coordenacao/emails')
def emails():
    """Quais e-mails o sistema envia no curso: a coordenação liga e desliga cada tipo (todos ligados por padrão)."""
    cursos = _cursos_gerenciaveis()
    if not cursos:
        return redirect('/meus-planos')
    curso = request.args.get('curso', '')
    curso = curso if curso in cursos else next(iter(cursos))
    s = servicos()
    config = s.config_emails.obter(curso)
    tipos = [{'chave': t, 'rotulo': r, 'descricao': d, 'ligado': t not in config['desligados']} for t, r, d in TIPOS_EMAIL]
    return render_template('coordenacao_emails.html', cursos=list(cursos.items()), curso=curso, nome_curso=cursos[curso],
                           tipos=tipos, config=config, smtp=s.colegiado.correio.ativo,
                           aviso=AVISOS.get(request.args.get('aviso', '')))


@bp.post('/coordenacao/emails')
def salvar_emails():
    curso = request.form.get('curso', '')
    if not mesma_origem():
        return texto('Origem inválida', 403)
    if not _pode_gerenciar(curso):
        return texto('Só a coordenação do curso (ou a administração) configura os e-mails dele.', 403)
    servicos().config_emails.salvar(curso, request.form.getlist('ligado'), email() or 'coordenação')
    return redirect(f'/coordenacao/emails?{urlencode({"curso": curso, "aviso": "emails"})}', 303)
