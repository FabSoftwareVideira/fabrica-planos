from urllib.parse import urlencode

from flask import Blueprint, redirect, render_template, request

from ..armazenamento import ppc
from ..paginas import meus_planos
from ..servicos.ementario import ROTULOS_CAMPOS, Invalido
from .comum import cursos_coordenados, eh_admin, email, mesma_origem, servicos, texto
from ..limites import ENVIO

# Ementário do PPC (Coordenação → Ementário do PPC): a ementa e a bibliografia de cada disciplina, com que a
# avaliação compara os planos. A coordenação do curso (e a administração) edita, importa o PDF de um PPC novo e
# revalida os planos do período; o NDE ou o NDB do curso consulta, com o histórico de alterações.
bp = Blueprint('ementario', __name__)

LIMITE_PDF = 30 * 1024 * 1024

AVISOS = {
    'salva': ('success', 'check-circle', 'Disciplina salva no ementário. As próximas avaliações já usam a versão nova.'),
    'removida': ('success', 'check-circle', 'Disciplina retirada do ementário.'),
    'importando': ('info', 'spinner', 'PDF recebido. O ementário está sendo extraído; isso leva cerca de um minuto.'),
    'aplicada': ('success', 'check-circle', 'Importação aplicada: {n} disciplina(s) do ementário mudaram. Para que os '
                                            'planos já enviados sejam comparados com o PPC novo, revalide os planos do período.'),
    'descartada': ('info', 'info-circle', 'Importação descartada; o ementário não mudou.'),
    'revalidando': ('success', 'sync', '{n} plano(s) do período entraram na fila de avaliação, com o ementário atual.'),
    'nada_revalidar': ('info', 'info-circle', 'Nenhum plano para revalidar no período: os enviados já têm revisão '
                                              'humana ou estão assinados (a avaliação automática não muda mais nada).'),
}


def _cursos():
    """{sigla: (nome, pode_editar)}: os cursos que a pessoa coordena (edita) e os em que é do NDE ou do NDB
    (consulta); a administração edita todos."""
    conhecidos = servicos().planos.cursos()
    if eh_admin():
        return {s: (conhecidos.get(s, s), True) for s in sorted(set(conhecidos) | set(ppc.CURSOS))}
    saida = {s: (conhecidos.get(s, ppc.CURSOS.get(s, s)), True) for s in cursos_coordenados()}
    for curso, papel in servicos().usuarios.papeis(email()):
        if papel in ('nde', 'ndb') and ppc.papel_vale(curso, papel) and curso not in saida:
            saida[curso] = (conhecidos.get(curso, ppc.CURSOS.get(curso, curso)), False)
    return dict(sorted(saida.items()))


def _aviso(chave, n=''):
    aviso = AVISOS.get(chave)
    if aviso:
        tipo, icone, msg = aviso
        return tipo, icone, msg.replace('{n}', str(n))
    return None


def _voltar(curso, **extra):
    return redirect('/coordenacao/ementario?' + urlencode({'curso': curso, **extra}), 303)


def _periodos(curso):
    """[(período, rótulo)] publicados do curso, o atual primeiro."""
    s = servicos()
    destaques = meus_planos.periodos_em_destaque()
    publicados = [p['periodo'] for p in s.disciplinas.planejamentos(curso) if p['situacao'] == 'publicado']
    publicados.sort(key=lambda p: (destaques.get(p) != 'Atual', [-int(x) for x in p.split('.')]))
    return [(p, s.avisos._titulo(curso, p)[1] + (' (atual)' if destaques.get(p) == 'Atual' else '')) for p in publicados]


@bp.get('/coordenacao/ementario')
def pagina():
    cursos = _cursos()
    if not cursos:
        return redirect('/meus-planos')
    curso = request.args.get('curso', '')
    curso = curso if curso in cursos else next(iter(cursos))
    nome_curso, pode = cursos[curso]
    s = servicos()
    disciplinas = s.ementario.disciplinas(curso)
    chave = request.args.get('d', '')
    selecionada = next((d for d in disciplinas if d['chave'] == chave), None)
    nova = pode and request.args.get('nova') == '1'
    ctx = {'cursos': [(c, n) for c, (n, _) in cursos.items()], 'curso': curso, 'nome_curso': nome_curso,
           'pode_editar': pode, 'coordena': eh_admin() or bool(cursos_coordenados()), 'disciplinas': disciplinas, 'selecionada': selecionada, 'nova': nova,
           'sem_ementa': sum(1 for d in disciplinas if not d['dados'] and not d['vaga_optativa']),
           'importacao': s.ementario.importacao(curso) if pode else None,
           'periodos': _periodos(curso) if pode else [],
           'historico': s.ementario.ementario.historico(curso, limite=20),
           'aviso': _aviso(request.args.get('aviso', ''), request.args.get('n', '')),
           'erro': request.args.get('erro', '')}
    if selecionada:
        ctx['temas'] = s.ementario.temas((selecionada['dados'] or {}).get('ementa', ''))
        ctx['historico_disciplina'] = s.ementario.ementario.historico(curso, chave=selecionada['chave'], limite=10)
    return render_template('coordenacao_ementario.html', **ctx)


def _so_quem_edita(curso):
    if not mesma_origem():
        return texto('Origem inválida', 403)
    if not (eh_admin() or curso in cursos_coordenados()):
        return texto('Só a coordenação do curso (ou a administração) altera o ementário do PPC.', 403)
    return None


@bp.post('/coordenacao/ementario')
def salvar():
    curso = request.form.get('curso', '')
    if (recusa := _so_quem_edita(curso)):
        return recusa
    s = servicos()
    chave, antiga = request.form.get('chave', ''), request.form.get('chave_antiga', '')
    if request.form.get('acao') == 'remover':
        s.ementario.ementario.remover(curso, antiga, email() or 'coordenação')
        return _voltar(curso, aviso='removida')
    try:
        s.ementario.salvar(curso, chave, request.form, email() or 'coordenação', antiga)
    except Invalido as erro:
        destino = {'d': antiga} if antiga else {'nova': '1'}
        return _voltar(curso, erro=str(erro), **destino)
    return _voltar(curso, d=' '.join(chave.split()), aviso='salva')


@bp.post('/coordenacao/ementario/importar')
@ENVIO
def importar():
    curso = request.form.get('curso', '')
    if (recusa := _so_quem_edita(curso)):
        return recusa
    arquivo = request.files.get('pdf')
    conteudo = arquivo.read(LIMITE_PDF + 1) if arquivo else b''
    if len(conteudo) > LIMITE_PDF:
        return _voltar(curso, erro='O PDF passa de 30 MB.')
    try:
        servicos().ementario.importar_pdf(curso, conteudo, arquivo.filename if arquivo else '', email() or 'coordenação')
    except Invalido as erro:
        return _voltar(curso, erro=str(erro))
    return redirect('/coordenacao/ementario/importacao?' + urlencode({'curso': curso}), 303)


@bp.get('/coordenacao/ementario/importacao')
def importacao():
    """O andamento da importação e, pronta, o que muda no ementário, para a coordenação escolher o que aplicar."""
    curso = request.args.get('curso', '')
    cursos = _cursos()
    if curso not in cursos or not cursos[curso][1]:
        return redirect('/coordenacao/ementario')
    s = servicos()
    estado = s.ementario.importacao(curso)
    if not estado:
        return _voltar(curso)
    atual = s.ementario.ementario.do_curso(curso) if estado['situacao'] == 'pronto' else {}
    return render_template('coordenacao_ementario_importacao.html', curso=curso, nome_curso=cursos[curso][0], coordena=True,
                           estado=estado, atual=atual, rotulos_campos=ROTULOS_CAMPOS)


@bp.post('/coordenacao/ementario/importacao')
def aplicar_importacao():
    curso = request.form.get('curso', '')
    if (recusa := _so_quem_edita(curso)):
        return recusa
    s = servicos()
    if request.form.get('acao') == 'descartar':
        s.ementario.descartar(curso)
        return _voltar(curso, aviso='descartada')
    try:
        n = s.ementario.aplicar(curso, request.form.getlist('aplicar'), request.form.getlist('remover'),
                                email() or 'coordenação')
    except Invalido as erro:
        return _voltar(curso, erro=str(erro))
    return _voltar(curso, aviso='aplicada', n=n)


@bp.post('/coordenacao/ementario/revalidar')
@ENVIO
def revalidar():
    """Põe na fila da IA os planos enviados do período que ainda não têm revisão humana nem assinatura, para
    serem comparados com o ementário atual."""
    curso, periodo = request.form.get('curso', ''), request.form.get('periodo', '')
    if (recusa := _so_quem_edita(curso)):
        return recusa
    s = servicos()
    vigentes = s.revisao.vigentes()
    alvos = [o['arquivo'] for o in s.disciplinas.ofertas.listar(curso=curso, periodo=periodo)
             if o['arquivo'] and s.planos.existe(o['arquivo']) and o['arquivo'] not in vigentes
             and not s.assinaturas.vigente(o['arquivo'])]
    for nome in alvos:
        s.validador.enfileirar(nome)
    return _voltar(curso, aviso='revalidando' if alvos else 'nada_revalidar', n=len(alvos))
