import json
from urllib.parse import quote

from ..armazenamento.csvsaida import CAMPOS_COLUNA
from ..avaliacao.prompt import LIMITE_PADRAO, LIMITES
from ..servicos.revisao import STATUS_REVISAO

# Relatório de um plano (templates/relatorio.html): monta os dados de cada campo e da navegação.

EXPLICACOES = {
    'coerencia': 'Avalia em conjunto os objetivos, a metodologia e os procedimentos de avaliação.',
    'referencias': 'Avaliada por contagem automática (mín. 3 básicas e 5 complementares), sem a IA.',
}
# Com o ementário do PPC da disciplina (armazenamento/ementarios), a ementa e as referências são comparadas com ele
EXPLICACOES_PPC = {
    'ementa': 'Comparada automaticamente com a ementa do PPC: cada tema do PPC é procurado no plano.',
    'referencias': ('Avaliada por contagem automática (mín. 3 básicas e 5 complementares) e comparada com a '
                    'bibliografia do PPC: as básicas do plano devem vir da básica do PPC.'),
}


def _resposta(raw):
    try:
        return json.dumps(json.loads(raw), ensure_ascii=False, indent=2)
    except (TypeError, ValueError):
        return raw


def _plano(linhas, indice):
    """Nome e link do plano vizinho (anterior/próximo); None fora da lista."""
    if not 0 <= indice < len(linhas):
        return None
    nome = linhas[indice].get('Arquivo', '')
    return {'nome': nome, 'url': '/relatorio?arquivo=' + quote(nome)}


def _ppc(chave, ppc):
    """O que o PPC diz deste campo, para mostrar ao lado do texto do plano (só ementa e referências)."""
    if not ppc:
        return None
    if chave == 'ementa' and ppc.get('ementa'):
        return {'disciplina': ppc['disciplina'], 'curso': ppc.get('curso', ''), 'ementa': ppc['ementa'],
                'faltando': (ppc.get('comparacao_ementa') or {}).get('faltando', [])}
    if chave == 'referencias' and (ppc.get('basicas') or ppc.get('complementares')):
        refs = ppc.get('comparacao_referencias') or {}
        no_plano = set(refs.get('basicas_do_ppc_em_qualquer_parte', [])) | set(
            refs.get('complementares_do_ppc_no_plano', []))
        return {'disciplina': ppc['disciplina'], 'curso': ppc.get('curso', ''),
                'basicas': [(r, r in no_plano) for r in ppc.get('basicas', [])],
                'complementares': [(r, r in no_plano) for r in ppc.get('complementares', [])]}
    return None


def _campos(linha, sec, ppc=None):
    campos = []
    for rotulo, chave in CAMPOS_COLUNA:
        do_ppc = _ppc(chave, ppc)
        campos.append({
            'ppc': do_ppc,
            'rotulo': rotulo,
            'status': linha.get(rotulo, ''),
            'obs': linha.get(rotulo + ' Obs', ''),
            'explicacao': EXPLICACOES_PPC[chave] if do_ppc else EXPLICACOES.get(chave, ''),
            # Sem detalhes (validação antiga) não há contagem nem texto extraído.
            'contagem': ((sec.get('ref_basicas', 0), sec.get('ref_complementares', 0))
                         if sec is not None and chave == 'referencias' else None),
            'mostrar_texto': sec is not None and chave != 'coerencia',
            'texto': (sec or {}).get(chave, '') or '',
            'limite': LIMITES.get(chave, LIMITE_PADRAO),
        })
    return campos


def contexto(linhas, indice, det, execucao, pode_revalidar=False, email=''):
    linha = linhas[indice]
    nome = linha.get('Arquivo', '')
    return {
        'email': email,
        'nome': nome,
        'linha': linha,
        'det': det,
        'indice': indice,
        'total': len(linhas),
        'pode_revalidar': pode_revalidar,
        'url_dashboard': '/dashboard#plano-' + str(indice),
        'anterior': _plano(linhas, indice - 1),
        'proximo': _plano(linhas, indice + 1),
        'url_pdf': ('/validacoes/' + execucao.id + '/pdf?arquivo=' + quote(nome)
                    if nome in execucao.pdfs() else ''),
        'campos': _campos(linha, (det or {}).get('secoes'), (det or {}).get('ppc')),
        'resposta_ia': _resposta((det or {}).get('resposta_ia')),
    }


AVISOS_REVISAO = {
    'salva': ('success', 'check-circle', 'Parecer registrado. Ele passa a ser o status oficial do plano.'),
    'desfeita': ('success', 'check-circle', 'Revisão desfeita. O plano volta a mostrar a avaliação da IA.'),
    'incompleta': ('danger', 'times-circle', 'Escolha o parecer e explique no comentário o que precisa mudar '
                                             '(obrigatório quando o plano não é aprovado ou o parecer difere da IA).'),
}


def contexto_revisao(revisao, papel, ident, aviso='', proprio=False):
    """Painel de revisão manual: o parecer vigente e, para quem tem papel no curso, o formulário.
    `proprio`: quem está vendo enviou o plano e não pode revisá-lo (o painel explica por quê); o
    coordenador do curso não entra aqui, porque pode revisar até os próprios planos."""
    return {
        'revisao': revisao,
        'papel_revisor': papel,
        'plano_proprio': proprio,
        'curso': (ident or {}).get('curso', ''),
        'opcoes_revisao': STATUS_REVISAO,
        'aviso_revisao': AVISOS_REVISAO.get(aviso),
    }
