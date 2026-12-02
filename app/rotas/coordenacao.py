import os
import re
import tempfile
import unicodedata
import zipfile
from urllib.parse import urlencode

from flask import Blueprint, redirect, render_template, request, send_file

from ..armazenamento.usuarios import PAPEIS_CURSO
from ..paginas import coordenacao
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
    execucao, linhas, idents, docentes, revisoes = dados_da_validacao()
    conhecidos = servicos().planos.cursos()
    if admin:
        siglas = sorted({i['sigla_curso'] for i in idents.values() if i} | set(meus))
    else:
        siglas = meus
    cursos = {sigla: conhecidos.get(sigla, sigla) for sigla in siglas}
    assinaturas = {nome: r['assinatura'] for nome, r in revisoes.items() if r.get('assinatura')}
    ctx = coordenacao.contexto(execucao, linhas, idents, docentes, revisoes, cursos,
                               request.args.get('curso', ''), request.args.get('periodo', ''),
                               revisaveis(idents), assinaturas=assinaturas, zip_assinados=_zip_assinados)
    # Revisor designado de cada plano; quem coordena o curso pode trocá-lo
    colegiado, curso = servicos().colegiado, ctx.get('curso', '')
    ctx['designacoes'] = colegiado.designacoes.todas(curso) if curso else {}
    ctx['membros'] = {m['email']: m for m in colegiado.membros(curso)} if curso else {}
    ctx['pode_designar'] = bool(curso) and _pode_gerenciar(curso)
    ctx['candidatos'] = ({p['arquivo']: colegiado.candidatos(p['arquivo'], curso) for p in ctx.get('planos', [])}
                         if ctx['pode_designar'] else {})
    ctx['aviso'] = AVISOS.get(request.args.get('aviso', ''))
    # Primeiros passos da coordenação (colegiado, disciplinas, docentes), para quem gerencia o curso
    if ctx['pode_designar']:
        s = servicos()
        colegiado_rotulo = ' / '.join(PAPEIS_CURSO[p] for p in colegiado.papeis(curso))
        ctx['colegiado_rotulo'] = colegiado_rotulo
        ctx['n_membros'] = len(ctx['membros'])
        ctx['passos'] = coordenacao.primeiros_passos(curso, s.disciplinas.tipo(curso), colegiado_rotulo,
                                                     ctx['n_membros'], s.disciplinas.planejamentos(curso))
    return render_template('coordenacao.html', **ctx)


AVISOS = {
    'revisor': ('success', 'check-circle', 'Revisor designado; ele recebeu um e-mail com o plano para revisar.'),
    'revisor_invalido': ('danger', 'times-circle', 'Escolha um membro do colegiado que não seja docente da disciplina.'),
    'adicionado': ('success', 'check-circle', 'Membro incluído no colegiado.'),
    'ja_membro': ('info', 'info-circle', 'Esse e-mail já faz parte do colegiado.'),
    'removido': ('success', 'check-circle', 'Membro retirado. Os planos que esperavam o parecer dele foram sorteados '
                                            'para outro membro.'),
    'invalido': ('danger', 'times-circle', 'E-mail inválido: use o e-mail institucional.'),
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
        return texto('Só a coordenação do curso (ou a administração) monta o colegiado dele.', 403)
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
