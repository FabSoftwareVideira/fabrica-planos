"""Ementário do PPC mantido pela coordenação (Coordenação → Ementário do PPC): carga inicial, edição, importação de
um PPC novo com a conferência do que muda, revalidação e uso na avaliação. Integração com o PostgreSQL."""
import pytest

from app.avaliacao import ementario_ppc, ppc_comparar
from conftest import servicos_de

COORD = {'X-Usuario-Email': 'coord@ifc.edu.br'}
NDE = {'X-Usuario-Email': 'nde@ifc.edu.br'}
OUTRO = {'X-Usuario-Email': 'fulano@ifc.edu.br'}
WEB = 'Desenvolvimento Web I'


@pytest.fixture
def app(fabrica):
    c, _ = fabrica(exigir_login=True, admins=frozenset({'admin@ifc.edu.br'}))
    s = servicos_de(c)
    for email, papel in (('coord@ifc.edu.br', 'coordenador'), ('nde@ifc.edu.br', 'nde')):
        s.usuarios.registrar_acesso(email)
        s.usuarios.adicionar_papel(email, 'CC', papel)
    s.usuarios.registrar_acesso('fulano@ifc.edu.br')
    return c, s


def test_carga_inicial_vem_do_ppc_e_a_avaliacao_usa_o_banco(app):
    c, s = app
    cc = s.ementario.ementario.do_curso('CC')
    assert cc[WEB]['codigo'] == 'CCC0723' and len(cc[WEB]['basicas']) == 3
    assert cc == {k: {**v, 'atualizado_em': cc[k]['atualizado_em'], 'atualizado_por': 'PPC vigente'}
                  for k, v in ppc_comparar.ementario_inicial('CC').items()}
    assert ppc_comparar.FONTE == s.ementario.ementario.do_curso  # a avaliação lê o que a coordenação mantém
    [carga] = s.ementario.ementario.historico('CC')
    assert carga['acao'] == 'carga'
    # Esvaziado pela coordenação, o curso não recebe a carga de novo
    for chave in list(cc):
        s.ementario.ementario.remover('CC', chave, 'coord@ifc.edu.br')
    s.ementario.ementario.preparar_esquema()
    assert s.ementario.ementario.do_curso('CC') == {}


def test_coordenacao_edita_a_disciplina_e_a_comparacao_muda(app):
    c, s = app
    r = c.post('/coordenacao/ementario', headers=COORD, data={
        'curso': 'CC', 'chave': WEB, 'chave_antiga': WEB, 'codigo': 'ccc0723',
        'ementa': 'Arquitetura cliente-servidor.  HTML e CSS. Frameworks web modernos.',
        'basicas': '1. FLANAGAN, David. JavaScript: o guia definitivo. Bookman, 2013.\n\n[2] HOGAN, B. HTML5 e CSS3. 2012.',
        'complementares': 'DIAS, Cláudia. Usabilidade na web. 2006.'})
    assert r.status_code == 303 and 'aviso=salva' in r.headers['Location']
    web = s.ementario.ementario.obter('CC', WEB)
    assert web['ementa'] == 'Arquitetura cliente-servidor. HTML e CSS. Frameworks web modernos.'
    assert web['basicas'] == ['FLANAGAN, David. JavaScript: o guia definitivo. Bookman, 2013.', 'HOGAN, B. HTML5 e CSS3. 2012.']
    assert web['codigo'] == 'CCC0723' and web['atualizado_por'] == 'coord@ifc.edu.br'
    [edicao, _] = s.ementario.ementario.historico('CC')
    assert edicao['acao'] == 'editada' and edicao['antes']['ementa'].startswith('Introdução ao modelo de arquitetura')
    # A comparação dos planos já usa a ementa nova
    achado = ppc_comparar.comparar({'sigla_curso': 'CC', 'codigo': 'CCC0723', 'disciplina': WEB},
                                   {'ementa': 'Introdução ao modelo de arquitetura e servidores Web.', 'referencias': ''})
    assert achado['ementa'].startswith('Arquitetura cliente-servidor') and achado['comparacao_ementa']['temas'] == 3
    html = c.get(f'/coordenacao/ementario?curso=CC&d={WEB}', headers=COORD).get_data(as_text=True)
    assert 'Os 3 temas procurados nos planos' in html and 'Histórico desta disciplina' in html


def test_inclui_optativa_e_retira(app):
    c, s = app
    c.post('/coordenacao/ementario', headers=COORD, data={'curso': 'CC', 'chave': 'Tópicos de Rust', 'ementa': 'Ownership.'})
    assert s.ementario.ementario.obter('CC', 'Tópicos de Rust')['ementa'] == 'Ownership.'
    r = c.post('/coordenacao/ementario', headers=COORD, data={'curso': 'CC', 'chave': '', 'ementa': ''})
    assert 'erro=' in r.headers['Location']
    c.post('/coordenacao/ementario', headers=COORD, data={'curso': 'CC', 'chave_antiga': 'Tópicos de Rust', 'acao': 'remover'})
    assert s.ementario.ementario.obter('CC', 'Tópicos de Rust') is None


def test_nde_consulta_mas_nao_altera_e_outros_nao_veem(app):
    c, s = app
    html = c.get('/coordenacao/ementario?curso=CC', headers=NDE).get_data(as_text=True)
    assert WEB in html and 'Importar PPC' not in html and 'Só a coordenação do curso altera o ementário' in html
    assert c.post('/coordenacao/ementario', headers=NDE, data={'curso': 'CC', 'chave': WEB, 'ementa': 'x'}).status_code == 403
    assert c.get('/coordenacao/ementario', headers=OUTRO).status_code == 302
    html = c.get('/coordenacao/ementario?curso=CC', headers=COORD).get_data(as_text=True)
    assert 'Importar PPC' in html and 'Ementário do PPC</a>' in html
    # "Optativa I" da matriz é vaga, não disciplina sem ementa
    assert 'Vaga de optativa' in html and 'disciplina(s) da matriz sem ementa' not in html


def test_importar_ppc_novo_mostra_o_que_muda_e_aplica_o_escolhido(app, monkeypatch):
    c, s = app
    atual = s.ementario.ementario.do_curso('CC')
    novo = {WEB: {**atual[WEB], 'ementa': 'Ementa nova de Web.'},
            'Algoritmos': atual['Algoritmos'],
            'Computação Quântica': {'codigo': '', 'ementa': 'Qubits.', 'basicas': ['NIELSEN, M. Quantum. 2010.'],
                                    'complementares': []}}
    itens = [{'nome_ppc': k, 'ano': None, **v} for k, v in novo.items()]
    monkeypatch.setattr(ementario_ppc, 'ler_pdf', lambda caminho: itens)
    r = c.post('/coordenacao/ementario/importar', headers=COORD,
               data={'curso': 'CC', 'pdf': (__import__('io').BytesIO(b'%PDF-1.4 ppc'), 'PPC-CC-2027.pdf')},
               content_type='multipart/form-data')
    assert r.status_code == 303 and r.headers['Location'] == '/coordenacao/ementario/importacao?curso=CC'
    estado = s.ementario.importacao('CC')
    assert estado['situacao'] == 'pronto' and estado['arquivo'] == 'PPC-CC-2027.pdf'
    dif = estado['diferencas']
    assert dif['novas'] == ['Computação Quântica'] and dif['alteradas'] == [(WEB, ['ementa'])] and dif['iguais'] == 1
    assert 'Fundamentos da Computação' in dif['removidas']
    assert any(a == 'Sem ementa no PPC: Fundamentos da Computação' for a in estado['avisos'])
    html = c.get('/coordenacao/ementario/importacao?curso=CC', headers=COORD).get_data(as_text=True)
    assert 'Ementa nova de Web.' in html and 'Computação Quântica' in html and 'Aplicar as marcadas' in html
    # Aplica a alterada e a nova; retira só uma das que saíram
    r = c.post('/coordenacao/ementario/importacao', headers=COORD, data={
        'curso': 'CC', 'acao': 'aplicar', 'aplicar': [WEB, 'Computação Quântica'], 'remover': ['Física']})
    assert r.status_code == 303 and 'aviso=aplicada' in r.headers['Location'] and 'n=3' in r.headers['Location']
    depois = s.ementario.ementario.do_curso('CC')
    assert depois[WEB]['ementa'] == 'Ementa nova de Web.' and depois[WEB]['codigo'] == 'CCC0723'
    assert 'Computação Quântica' in depois and 'Física' not in depois and 'Fundamentos da Computação' in depois
    assert s.ementario.importacao('CC') is None  # a importação aplicada sai
    acoes = {h['chave']: h['acao'] for h in s.ementario.ementario.historico('CC')}
    assert acoes[WEB] == 'importada' and acoes['Computação Quântica'] == 'importada_nova'
    assert acoes['Física'] == 'importada_removida'


def test_importacao_recusa_o_que_nao_e_pdf_e_registra_falha(app, monkeypatch):
    c, s = app
    r = c.post('/coordenacao/ementario/importar', headers=COORD,
               data={'curso': 'CC', 'pdf': (__import__('io').BytesIO(b'texto'), 'a.pdf')}, content_type='multipart/form-data')
    assert 'erro=' in r.headers['Location'] and s.ementario.importacao('CC') is None
    monkeypatch.setattr(ementario_ppc, 'ler_pdf', lambda caminho: [])
    c.post('/coordenacao/ementario/importar', headers=COORD,
           data={'curso': 'CC', 'pdf': (__import__('io').BytesIO(b'%PDF-1.4'), 'outro.pdf')}, content_type='multipart/form-data')
    estado = s.ementario.importacao('CC')
    assert estado['situacao'] == 'erro' and 'Nenhuma disciplina com ementa' in estado['erro']
    html = c.get('/coordenacao/ementario/importacao?curso=CC', headers=COORD).get_data(as_text=True)
    assert 'A importação falhou.' in html
    c.post('/coordenacao/ementario/importacao', headers=COORD, data={'curso': 'CC', 'acao': 'descartar'})
    assert s.ementario.importacao('CC') is None
    assert c.post('/coordenacao/ementario/importar', headers=NDE, data={'curso': 'CC'}).status_code == 403


def test_revalidar_planos_do_periodo(app, monkeypatch):
    c, s = app
    s.disciplinas.criar_planejamento('CC', '2027.1', 'coord@ifc.edu.br')
    o = s.disciplinas.ofertas.criar('CC', '2027.1', WEB, 'CCC0723', 60, 4, '01')
    s.disciplinas.ofertas.definir_docentes(o['id'], ['fulano@ifc.edu.br'])
    c.post('/disciplinas/CC/2027.1/publicar', headers=COORD, data={'confirmo': '1'})
    r = c.post('/coordenacao/ementario/revalidar', headers=COORD, data={'curso': 'CC', 'periodo': '2027.1'})
    assert 'aviso=nada_revalidar' in r.headers['Location']  # nenhum plano enviado ainda
    arquivo = s.disciplinas.ofertas.obter(o['id'])['arquivo']
    monkeypatch.setattr(s.planos, 'existe', lambda nome: nome == arquivo)
    na_fila = []
    monkeypatch.setattr(s.validador, 'enfileirar', na_fila.append)
    r = c.post('/coordenacao/ementario/revalidar', headers=COORD, data={'curso': 'CC', 'periodo': '2027.1'})
    assert 'aviso=revalidando' in r.headers['Location'] and na_fila == [arquivo]
    assert c.post('/coordenacao/ementario/revalidar', headers=NDE, data={'curso': 'CC', 'periodo': '2027.1'}).status_code == 403
