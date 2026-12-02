from urllib.parse import quote

from ..armazenamento.csvsaida import CAMPOS_COLUNA
from ..avaliacao import identificacao

# Visão da coordenação (templates/coordenacao.html): a situação dos planos de um curso na validação atual,
# por período. Cada coordenador vê os cursos que coordena; a administração vê todos. Com revisão vigente,
# o status do revisor vale sobre o da IA, como no dashboard.

SITUACOES = [('OK', 'Aprovados', '#168821'), ('PENDENTE', 'Pendentes', '#a15c00'),
             ('REPROVADO', 'Reprovados', '#c51d1d'), ('ERRO', 'Com erro', '#6b7280')]
TODOS = 'todos'


def _pct(n, total):
    return round(n / total * 100) if total else 0


def _contagem(planos):
    total = len(planos)
    return [{'status': status, 'rotulo': rotulo, 'cor': cor, 'n': n, 'pct': _pct(n, total)}
            for status, rotulo, cor in SITUACOES
            for n in [sum(1 for p in planos if p['status'] == status)]]


def _periodos(planos):
    """[(período, título)] dos planos, o mais recente primeiro."""
    vistos = {p['ident']['periodo']: p['ident'] for p in planos if p['ident'].get('periodo')}
    return [(per, identificacao.titulo_periodo(ident))
            for per, ident in sorted(vistos.items(), key=lambda par: identificacao.grupo_periodo(par[1])[2])]


def _plano(linha, ident, docentes, revisao, revisavel, assinatura=None):
    arquivo = linha.get('Arquivo', '')
    relatorio = '/relatorio?arquivo=' + quote(arquivo)
    return {
        'arquivo': arquivo,
        'disciplina': ident['disciplina'] + (' · Turma ' + ident['turma'] if ident['turma'] else ''),
        'codigo': ident['codigo'],
        'ident': ident,
        'docentes': list(docentes) or ['Sem docente identificado'],
        'status': (revisao or {}).get('status') or linha.get('Status Geral', ''),
        'status_ia': linha.get('Status Geral', ''),
        'revisao': revisao,
        # Campos que a IA (e as regras) não aprovaram: o que mais falta nos planos do curso.
        'problemas': [rotulo for rotulo, _ in CAMPOS_COLUNA if linha.get(rotulo) != 'OK'],
        'url_relatorio': relatorio,
        'url_revisar': relatorio + '#revisao' if revisavel else '',
        'assinatura': assinatura,
    }


def _docentes(planos):
    """Linhas da tabela por docente: planos, situação de cada um e quantos aguardam revisão."""
    por_docente = {}
    for p in planos:
        for nome in p['docentes']:
            por_docente.setdefault(nome, []).append(p)
    linhas = []
    for nome, dele in por_docente.items():
        contagem = {c['status']: c['n'] for c in _contagem(dele)}
        linhas.append({'nome': nome, 'total': len(dele), 'contagem': contagem,
                       'aguardando': sum(1 for p in dele if not p['revisao']),
                       'pendencias': len(dele) - contagem['OK']})
    # Quem tem mais planos a ajustar primeiro.
    return sorted(linhas, key=lambda l: (-l['pendencias'], l['nome']))


def contexto(execucao, linhas, idents, docentes, revisoes, cursos, curso, periodo, revisaveis=(),
             assinaturas=None, zip_assinados=None):
    """`cursos`: {sigla: nome} que o usuário pode ver; `curso` e `periodo`: os pedidos (vazios: o primeiro
    curso e o período mais recente dele). `assinaturas`: {arquivo: resumo}. `zip_assinados(curso, periodo)`:
    (endereço do zip dos planos assinados, quantos), para o botão de exportar."""
    assinaturas = assinaturas or {}
    ctx = {'execucao': execucao, 'cursos': list(cursos.items()), 'curso': '', 'nome_curso': '',
           'periodos': [], 'periodo': '', 'planos': [], 'meta': execucao.meta() if execucao else {}}
    if not cursos:
        return ctx
    curso = curso if curso in cursos else next(iter(cursos))
    ctx.update({'curso': curso, 'nome_curso': cursos[curso]})

    do_curso = [_plano(l, idents[l.get('Arquivo')], docentes.get(l.get('Arquivo'), ()),
                       revisoes.get(l.get('Arquivo')), l.get('Arquivo') in revisaveis,
                       assinaturas.get(l.get('Arquivo')))
                for l in linhas if (idents.get(l.get('Arquivo')) or {}).get('sigla_curso') == curso]
    periodos = _periodos(do_curso)
    validos = [p for p, _ in periodos]
    periodo = periodo if periodo in validos or periodo == TODOS else (validos[0] if validos else TODOS)
    planos = do_curso if periodo == TODOS else [p for p in do_curso if p['ident'].get('periodo') == periodo]
    # Primeiro o que precisa de atenção: não aprovados e, depois, os que ninguém revisou ainda.
    planos.sort(key=lambda p: (p['status'] == 'OK', bool(p['revisao']), p['ident']['disciplina'], p['ident']['turma']))

    total = len(planos)
    revisados = sum(1 for p in planos if p['revisao'])
    discordam = sum(1 for p in planos if p['revisao'] and not p['revisao']['concorda'])
    campos = [(rotulo, n, _pct(n, total)) for rotulo, _ in CAMPOS_COLUNA
              for n in [sum(1 for p in planos if rotulo in p['problemas'])] if n]
    campos.sort(key=lambda c: -c[1])
    titulo_periodo = dict(periodos).get(periodo, 'Todos os períodos')
    # Exportação do período escolhido: o zip dos planos assinados
    zip_, n_assinados = zip_assinados(curso, '' if periodo == TODOS else periodo) if zip_assinados else ('', 0)
    ctx.update({
        'periodos': periodos + ([(TODOS, 'Todos os períodos')] if len(periodos) > 1 else []),
        'periodo': periodo,
        'titulo_periodo': titulo_periodo,
        'planos': planos,
        'total': total,
        'situacoes': _contagem(planos),
        'revisados': revisados,
        'aguardando': total - revisados,
        'pct_revisados': _pct(revisados, total),
        'discordam': discordam,
        'campos': campos,
        'docentes': _docentes(planos),
        'url_zip': zip_,
        'n_assinados': n_assinados,
    })
    return ctx


def primeiros_passos(curso, tipo, colegiado, n_membros, planejamentos):
    """O que a coordenação precisa fazer para os planos do curso chegarem (mostrado enquanto não há planos):
    montar o colegiado, planejar e publicar as disciplinas, vincular os docentes e esperar os envios.
    `colegiado`: 'NDE' ou 'NDB'; `planejamentos`: os do curso, do mais recente (Disciplinas.planejamentos)."""
    unidade = 'ano' if tipo == 'anual' else 'semestre'
    publicado = next((p for p in planejamentos if p['situacao'] == 'publicado'), None)
    rascunho = next((p for p in planejamentos if p['situacao'] != 'publicado'), None)
    atual = publicado or rascunho
    passos = [{
        'titulo': f'Monte o {colegiado} do curso',
        'texto': f'Inclua pelo e-mail institucional os membros do {colegiado}, mesmo quem ainda não entrou no sistema. '
                 'Cada plano avaliado pela IA é sorteado para um deles revisar.',
        'feito': n_membros > 0,
        'situacao': f'{n_membros} membro{"s" if n_membros != 1 else ""}' if n_membros else 'Nenhum membro ainda',
        'link': f'/coordenacao/colegiado?curso={curso}', 'acao': 'Ver membros' if n_membros else 'Incluir membros',
    }]
    if publicado:
        n = publicado['disciplinas']
        situacao = f'{publicado["periodo"]} publicado ({n} disciplina{"s" if n != 1 else ""})'
        link, acao = '/disciplinas', 'Ver planejamentos'
    elif rascunho:
        situacao = f'Rascunho de {rascunho["periodo"]} ainda não publicado: os docentes ainda não veem as disciplinas'
        link, acao = f'/disciplinas/{curso}/{rascunho["periodo"]}/revisao', 'Continuar e publicar'
    else:
        situacao, link, acao = 'Nenhum período planejado', f'/disciplinas/novo?curso={curso}', f'Planejar o {unidade}'
    passos.append({
        'titulo': f'Planeje as disciplinas do {unidade}',
        'texto': f'A partir da matriz do PPC, escolha as {"séries" if tipo == "anual" else "fases"} que terão turma, '
                 'ajuste as disciplinas e publique.',
        'feito': bool(publicado), 'situacao': situacao, 'link': link, 'acao': acao,
    })
    sem_docente = atual['sem_docente'] if atual else 0
    passos.append({
        'titulo': 'Vincule os docentes de cada disciplina',
        'texto': 'Pelo e-mail institucional. Cada docente vê as suas disciplinas em Meus planos, mesmo no primeiro acesso.',
        'feito': bool(atual and atual['disciplinas'] and not sem_docente),
        'situacao': ('Planeje as disciplinas primeiro' if not atual or not atual['disciplinas'] else
                     f'{sem_docente} disciplina{"s" if sem_docente != 1 else ""} sem docente' if sem_docente else
                     'Todas as disciplinas têm docente'),
        'link': f'/disciplinas/{curso}/{atual["periodo"]}/docentes' if atual and atual['disciplinas'] else '',
        'acao': 'Vincular docentes',
    })
    enviados = publicado['enviados'] if publicado else 0
    passos.append({
        'titulo': 'Os docentes enviam os planos',
        'texto': 'Cada docente envia o PDF do plano em Meus planos. A IA avalia, um membro do colegiado é sorteado e '
                 'recebe um e-mail para revisar; aprovado, o docente assina com o gov.br. Os planos aparecem aqui.',
        'feito': enviados > 0,
        'situacao': (f'{enviados} de {publicado["disciplinas"]} planos enviados' if publicado else
                     'Depois de publicar as disciplinas'),
        'link': '', 'acao': '',
    })
    return passos
