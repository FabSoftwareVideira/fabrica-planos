"""Comparação da ementa e das referências do plano com o ementário do PPC (avaliacao/ppc_comparar.py)."""
import pytest
from app.avaliacao import ppc_comparar as pc
from app.avaliacao.regras import aplicar_regras
from app.avaliacao import ementario_ppc

INFO = pc.ementario_inicial('INFO')


@pytest.fixture(autouse=True)
def _sem_banco(monkeypatch):
    """Aqui a comparação usa a carga inicial (JSON), não o banco de outra aplicação criada nos testes."""
    monkeypatch.setattr(pc, 'FONTE', None)
LOGICA = INFO['Lógica de Programação']

# Referências como saem do texto do SIGAA: o tipo (Livro) cai no meio das linhas
REFS_DO_PPC = """BORATTI, I. C.; OLIVEIRA, A. B. Introdução à Programação: Algoritmos. 4ª ed.
Livro
Florianópolis: Visual Books, 2013.
Livro FORBELLONE, André Luiz Villar. Lógica de programação: a construção de algoritmos e estruturas de dados. 3. ed. Pearson. 2005
Livro CORMEN, Thomas H. Algoritmos: teoria e prática. Elsevier. 2012
Referências Complementares
Livro DEITEL, Paul. Java: como programar. 8. ed. Pearson. 2010
"""
REFS_DE_FORA = """Livro BORATTI, I. C. Introdução à Programação: Algoritmos. Visual Books. 2007
Livro MANZANO, J. A. Algoritmos: lógica para desenvolvimento. Érica. 2016
Livro PUGA, Sandra. Lógica de programação e estruturas de dados. Pearson. 2016
Referências Complementares
"""


def test_ementario_do_info_tem_as_disciplinas_da_matriz():
    for nome in ('Língua Portuguesa I', 'Lógica de Programação', 'Web Design', 'Matemática III', 'Programação II'):
        assert INFO[nome]['ementa'] and len(INFO[nome]['basicas']) >= 3, nome
    assert INFO['Matemática I']['ementa'].startswith('- Teoria dos Conjuntos')
    assert 'Conteúdos integradores' not in INFO['Matemática I']['ementa']


def test_encontra_a_disciplina_pelo_nome_do_sigaa():
    assert pc.encontrar({'sigla_curso': 'INFO', 'codigo': 'INC0713-1', 'disciplina': 'Web Design'})[0] == 'Web Design'
    achado = pc.encontrar({'sigla_curso': 'INFO', 'codigo': '', 'disciplina': 'Língua Portuguesa e Literatura I'})
    assert achado[0] == 'Língua Portuguesa I'
    assert pc.encontrar({'sigla_curso': 'INFO', 'codigo': '', 'disciplina': 'Artes'}) is None  # I ou II?
    # Na graduação, pelo código do SIGAA, mesmo com outro nome
    assert pc.encontrar({'sigla_curso': 'CC', 'codigo': 'CCC0723', 'disciplina': 'Web I'})[0] == 'Desenvolvimento Web I'
    assert pc.encontrar({'sigla_curso': 'XX', 'codigo': 'XXC0101', 'disciplina': 'Web Design'}) is None
    assert pc.encontrar(None) is None


def test_ementa_igual_ao_ppc_mesmo_com_outra_quebra_de_linha():
    texto = LOGICA['ementa'].replace('. ', '.\n').upper()
    assert pc.comparar_ementa(texto, LOGICA['ementa']) == {'cobertura': 1.0, 'temas': 10, 'faltando': []}


def test_ementa_diferente_aponta_os_temas_que_faltam():
    metade = 'Introdução à lógica de programação. Conceitos básicos sobre algoritmos. Tipos de dados.'
    r = pc.comparar_ementa(metade, LOGICA['ementa'])
    assert r['cobertura'] == 0.3 and 'Vetores e matrizes' in r['faltando']


def test_referencias_do_ppc_sao_achadas_mesmo_com_outra_edicao():
    r = pc.comparar_referencias(REFS_DO_PPC, LOGICA)
    assert len(r['basicas_do_ppc_no_plano']) == 3
    assert [x.split(',')[0] for x in r['complementares_do_ppc_no_plano']] == ['DEITEL']
    r = pc.comparar_referencias(REFS_DE_FORA, LOGICA)
    assert [x.split(',')[0] for x in r['basicas_do_ppc_no_plano']] == ['BORATTI']


def _validacao():
    campos = ['identificacao', 'ementa', 'metodologia', 'procedimentos_avaliacao', 'objetivos_geral',
              'objetivos_especificos', 'conteudo_programatico', 'cronograma', 'avaliacoes', 'referencias',
              'horario_atendimento', 'coerencia']
    return {**{c: {'status': 'OK', 'obs': ''} for c in campos}, 'status_geral': 'OK', 'obs_geral': ''}


def _regras(ementa, refs, nb=3):
    ident = {'sigla_curso': 'INFO', 'codigo': '', 'disciplina': 'Lógica de Programação'}
    ppc = pc.comparar(ident, {'ementa': ementa, 'referencias': refs})
    return aplicar_regras(_validacao(), {'refBasicas': nb, 'refComplementares': 5, 'temObjGeral': True,
                                         'temObjEspecificos': True, 'temHorarioAtendimento': True,
                                         'temEmenta': bool(ementa), 'ppc': ppc})


def test_plano_conforme_o_ppc_fica_ok():
    v = _regras(LOGICA['ementa'], REFS_DO_PPC)
    assert v['ementa'] == {'status': 'OK', 'obs': 'Ementa conforme o PPC (10 de 10 temas).'}
    assert v['referencias']['status'] == 'OK' and 'As básicas constam no PPC.' in v['referencias']['obs']
    assert '1 de 5 complementares do PPC citadas.' in v['referencias']['obs']
    assert v['status_geral'] == 'OK'


def test_ementa_e_basicas_fora_do_ppc_ficam_incompletas():
    v = _regras('Introdução à lógica de programação. Tipos de dados.', REFS_DE_FORA)
    assert v['ementa']['status'] == 'INCOMPLETO'
    assert v['ementa']['obs'].startswith('A ementa difere da do PPC: faltam 8 de 10 temas (')
    assert v['referencias']['status'] == 'INCOMPLETO'
    assert 'Só 1 das 3 básicas do plano estão na bibliografia básica do PPC' in v['referencias']['obs']
    assert v['status_geral'] == 'PENDENTE'


def test_ementa_vazia_com_ppc_fica_ausente():
    v = _regras('', REFS_DO_PPC)
    assert v['ementa'] == {'status': 'AUSENTE', 'obs': 'Ementa não preenchida: copie a ementa do PPC.'}


def test_sem_ementario_a_avaliacao_da_ia_fica():
    v = aplicar_regras(_validacao(), {'refBasicas': 3, 'refComplementares': 5, 'temObjGeral': True,
                                      'temObjEspecificos': True, 'temHorarioAtendimento': True, 'ppc': None})
    assert v['ementa'] == {'status': 'OK', 'obs': ''} and v['referencias']['obs'] == '3 referências básicas e 5 complementares.'


def test_extrator_do_ementario():
    texto = """4.7. Ementário
COMPONENTES CURRICULARES DO 1º ANO
Componente Curricular
LÓGICA DE PROGRAMAÇÃO (1º ano) - 120h
Ementa:
Algoritmos. Tipos de dados.
Conteúdos integradores: Matemática: funções.
Bibliografia
1. BORATTI, I. C. Introdução à Programação: Algoritmos. 3ª ed. Florianópolis: Visual Books,
2007.
2 CORMEN, T. H. Algoritmos: Teoria e Prática. Elsevier, 2012.
57
Bibliografia complementar
1.DEITEL, H. M. Java como programar. Pearson, 2010.
Componente Curricular (Optativa)
Robótica - 60h (3º ano)
Objetivo Geral: montar robôs.
Ementa: Motores. Eletrônica.
Bibliografia:
SEVERINO, A. J. Metodologia do Trabalho Científico. Cortez.
XAVIER, Carlos. Gerenciamento de projetos. Saraiva, 2016.
Componente Curricular: LIBRAS
Ementa: Conforme definida em PPC de qualificação profissional institucional
4.8. Relação teoria e prática
"""
    itens = ementario_ppc.extrair(texto)
    assert [(i['nome_ppc'], i['ano']) for i in itens] == [('LÓGICA DE PROGRAMAÇÃO', 1), ('Robótica', 3)]
    assert itens[0]['ementa'] == 'Algoritmos. Tipos de dados.'
    assert itens[0]['basicas'] == ['BORATTI, I. C. Introdução à Programação: Algoritmos. 3ª ed. Florianópolis: '
                                   'Visual Books, 2007.', 'CORMEN, T. H. Algoritmos: Teoria e Prática. Elsevier, 2012.']
    assert itens[0]['complementares'] == ['DEITEL, H. M. Java como programar. Pearson, 2010.']
    assert len(itens[1]['basicas']) == 2 and itens[1]['ementa'] == 'Motores. Eletrônica.'
    assert ementario_ppc.titulo('LEGISLAÇÃO APLICADA À INFORMÁTICA II') == 'Legislação Aplicada à Informática II'


def test_ementarios_de_cc_e_pedagogia_cobrem_a_matriz():
    from app.armazenamento import ppc
    for curso in ('CC', 'LP', 'INFO'):
        ementario = pc.ementario_inicial(curso)
        sem = [d[2] for d in ppc.MATRIZES[curso] if d[2] not in ementario and not d[2].startswith('Optativa')]
        assert sem == ([] if curso != 'INFO' else ['Língua Estrangeira - Inglês I', 'Língua Estrangeira - Inglês II'])
    assert pc.ementario_inicial('CC')['Trabalho de Conclusão de Curso']['codigo'] == 'CCC0749'
    assert pc.ementario_inicial('LP')['Pesquisa e Processos Educativos III']['codigo'] == 'LPC0711'


def test_plano_real_de_desenvolvimento_web_confere_com_o_ppc():
    ementa = ('Introdução ao modelo de arquitetura e servidores Web.\nLinguagem de\nmarcação. Linguagem de scripts. '
              'Folhas de estilo.\nLinguagem do lado do\nservidor. Desenvolvimento de aplicações Web dinâmicas e\n'
              'banco de\ndados.')
    refs = """HOGAN, Brian P. HTML 5 and CSS3: desenvolva hoje com o padrão de amanhã. . Rio de Janeiro: Editora Ciência
Livro
Moderna. 2012
MANZANO, José Augusto N. G; TOLEDO, Suely Alves de. Guia de orientação e desenvolvimento de sites HTML,
Livro
XHTML, CSS e Java Script/JScript. . São Paulo: Érica. 2008
Livro PRESSMAN, Roger S. Engenharia web. . Rio de Janeiro: Livros Técnicos e Científicos. 2009
Referências Complementares
Livro DIAS, Cláudia. Usabilidade na WEB: criando portais mais acessíveis. 2. Alta Books. 2006
"""
    r = pc.comparar({'sigla_curso': 'CC', 'codigo': 'CCC0723', 'disciplina': 'Desenvolvimento Web I'},
                    {'ementa': ementa, 'referencias': refs})
    assert r['comparacao_ementa'] == {'cobertura': 1.0, 'temas': 6, 'faltando': []}
    assert len(r['comparacao_referencias']['basicas_do_ppc_no_plano']) == 3


def test_extrator_do_ementario_em_tabela():
    linhas = [
        ['Componente Curricular', '', 'PESQUISA E PROCESSOS', '', 'Carga Horária', '90h'],
        ['', '', 'EDUCATIVOS I', '', '', ''],
        ['Ementa', '', 'Tipos de conhecimento.\nMétodo científico.', '', '', ''],
        ['Bibliografia Básica', '', 'ARIÈS, Philippe. História social da criança. Zahar, 1981.\nCORAZZA, Sandra.\n'
                                    'História da Infância sem Fim. Unijuí, 2004.', '', '', ''],
        ['', '', 'DEL PRIORE, Mary. História das crianças no Brasil. Contexto, 2010.', '', '', ''],  # outra página
        ['Bibliografia', '', 'KRAMER, Sônia. A infância e sua singularidade. MEC, 2007.', '', '', ''],
        ['Complementar', '', 'RESENDE, Haroldo de (Org.). O governo da infância. Autêntica, 2015.', '', '', ''],
        ['Componente\nCurricular', 'Tópicos Especiais VIII 60', 'Carga\nHorária'],
        ['Ementa', 'Informática na saúde.'],
        ['Bibliografia Básica', '[1] SILVA, A. Saúde digital. 2020.\n[2] SOUZA, B. Dados em saúde. 2021.'],
        ['Bibliografia\nComplementar', '[1] LIMA, C. Prontuário eletrônico. 2019.'],
        ['Estágio Curricular Supervisionado', '405h'],  # outra tabela, fora do ementário
        ['', 'Laboratório de hardware'],
    ]
    a, b = ementario_ppc.extrair_tabelas(linhas)
    assert (a['nome_ppc'], a['carga'], a['ementa']) == ('PESQUISA E PROCESSOS EDUCATIVOS I', 90,
                                                         'Tipos de conhecimento. Método científico.')
    assert [r.split(',')[0] for r in a['basicas']] == ['ARIÈS', 'CORAZZA', 'DEL PRIORE']
    assert [r.split(',')[0] for r in a['complementares']] == ['KRAMER', 'RESENDE']
    assert b['nome_ppc'] == 'Tópicos Especiais VIII' and len(b['basicas']) == 2
    assert b['complementares'] == ['LIMA, C. Prontuário eletrônico. 2019.']
