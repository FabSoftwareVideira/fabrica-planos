from datetime import date
from urllib.parse import quote

from ..armazenamento.csvsaida import CAMPOS_COLUNA

# Visão da coordenação (templates/coordenacao.html): a situação dos planos de um curso num período, a partir das
# disciplinas do planejamento (assim um período aparece mesmo antes do primeiro envio). Cada disciplina está numa
# etapa, do vínculo do docente até a assinatura. Planos antigos, enviados sem disciplina, entram pela validação.

# Etapas, na ordem do fluxo: (chave, rótulo, cor)
ETAPAS = [
    ('sem_docente', 'Sem docente', '#6b7280'),
    ('aguardando_envio', 'Aguardando envio', '#a15c00'),
    ('na_ia', 'Em avaliação automática', '#155bcb'),
    ('aguardando_revisao', 'Aguardando parecer', '#7a4cc2'),
    ('ajustes', 'Ajustes solicitados', '#c51d1d'),
    ('aprovado', 'Aprovado · falta assinar', '#0c7a6b'),
    ('assinado', 'Assinado', '#168821'),
]
ROTULOS = {chave: rotulo for chave, rotulo, _ in ETAPAS}
# Primeiro o que pede ação da coordenação ou do núcleo docente; o que já terminou, no fim
ORDEM = {'ajustes': 0, 'aguardando_revisao': 1, 'sem_docente': 2, 'aguardando_envio': 3, 'na_ia': 4,
         'aprovado': 5, 'assinado': 6}


PARADO = 7  # dias na mesma etapa a partir dos quais o plano aparece como parado


def _pct(n, total):
    return round(n / total * 100) if total else 0


def etapa(tem_docente, tem_pdf, na_ia, linha, revisao, assinatura):
    """Em que ponto do fluxo o plano está."""
    if not tem_docente:
        return 'sem_docente'
    if not tem_pdf:
        return 'aguardando_envio'
    if assinatura:
        return 'assinado'
    if revisao:
        return 'aprovado' if revisao['status'] == 'OK' else 'ajustes'
    if na_ia or linha is None:
        return 'na_ia'
    return 'aguardando_revisao'


def linha_plano(*, arquivo, disciplina, codigo, fase, docentes, etapa_, linha, revisao, assinatura, designacao,
                revisor_nome, revisavel, desde='', prazo='', avisos=()):
    """`desde`: quando o plano entrou na etapa atual (para "parado há X dias"); `prazo`: data limite de envio
    do período ('AAAA-MM-DD')."""
    relatorio = '/relatorio?arquivo=' + quote(arquivo) if arquivo and linha is not None else ''
    return {
        'arquivo': arquivo, 'disciplina': disciplina, 'codigo': codigo, 'fase': fase, 'docentes': docentes,
        'etapa': etapa_, 'rotulo_etapa': ROTULOS[etapa_],
        'status_ia': (linha or {}).get('Status Geral', ''), 'revisao': revisao, 'assinatura': assinatura,
        'designacao': designacao, 'revisor': revisor_nome,
        # Campos que a IA (e as regras) não aprovaram: o que mais falta nos planos do curso
        'problemas': [rotulo for rotulo, _ in CAMPOS_COLUNA if linha and linha.get(rotulo) != 'OK'],
        'url_relatorio': relatorio, 'url_revisar': relatorio + '&modo=revisao#revisao' if relatorio and revisavel else '',
        'desde': desde, 'dias': _dias(desde) if etapa_ != 'assinado' else None,
        'avisos': list(avisos),  # histórico de e-mails da disciplina (publicação, lembretes, parecer...)
        # Sem plano depois da data limite
        'atrasado': bool(prazo) and etapa_ in ('sem_docente', 'aguardando_envio') and date.today().isoformat() > prazo,
    }


def _dias(desde):
    try:
        return (date.today() - date.fromisoformat(desde[:10])).days
    except (TypeError, ValueError):
        return None



def resumo(planos, filtro='', ordem=''):
    """Contagens por etapa, andamento, o que mais falta e a tabela por docente."""
    total = len(planos)
    etapas = [{'chave': c, 'rotulo': r, 'cor': cor, 'n': n, 'pct': _pct(n, total)}
              for c, r, cor in ETAPAS for n in [sum(1 for p in planos if p['etapa'] == c)]]
    com_ia = [p for p in planos if p['status_ia']]
    campos = sorted(((rotulo, n, _pct(n, len(com_ia))) for rotulo, _ in CAMPOS_COLUNA
                     for n in [sum(1 for p in com_ia if rotulo in p['problemas'])] if n), key=lambda c: -c[1])
    por_docente = {}
    for p in planos:
        for nome in p['docentes'] or ['Sem docente']:
            por_docente.setdefault(nome, []).append(p)
    docentes = sorted(({'nome': nome, 'total': len(dele),
                        'sem_envio': sum(1 for p in dele if p['etapa'] == 'aguardando_envio'),
                        'ajustes': sum(1 for p in dele if p['etapa'] == 'ajustes'),
                        'concluidos': sum(1 for p in dele if p['etapa'] in ('aprovado', 'assinado'))}
                       for nome, dele in por_docente.items()),
                      key=lambda d: (-(d['sem_envio'] + d['ajustes']), d['nome']))
    visiveis = [p for p in planos if not filtro or p['etapa'] == filtro]
    if ordem == 'parado':  # há mais tempo na mesma etapa primeiro
        visiveis.sort(key=lambda p: (-(p['dias'] if p['dias'] is not None else -1), p['disciplina']))
    else:
        visiveis.sort(key=lambda p: (ORDEM[p['etapa']], p['fase'] or 99, p['disciplina']))
    assinados = sum(1 for p in planos if p['etapa'] == 'assinado')
    enviados = sum(1 for p in planos if p['etapa'] not in ('sem_docente', 'aguardando_envio'))
    return {'total': total, 'etapas': etapas, 'campos': campos, 'por_docente': docentes, 'planos': visiveis,
            'filtro': filtro, 'assinados': assinados, 'pct_assinados': _pct(assinados, total),
            'enviados': enviados, 'pct_enviados': _pct(enviados, total), 'ordem': ordem,
            'parados': sum(1 for p in planos if p['dias'] is not None and p['dias'] >= PARADO),
            'atrasados': sum(1 for p in planos if p['atrasado']), 'limite_parado': PARADO}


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
        'texto': 'Cada docente envia o PDF do plano em Meus planos. A IA avalia, um membro do núcleo docente é sorteado e '
                 'recebe um e-mail para revisar; aprovado, o docente assina com o gov.br. Os planos aparecem aqui.',
        'feito': enviados > 0,
        'situacao': (f'{enviados} de {publicado["disciplinas"]} planos enviados' if publicado else
                     'Depois de publicar as disciplinas'),
        'link': '', 'acao': '',
    })
    return passos
