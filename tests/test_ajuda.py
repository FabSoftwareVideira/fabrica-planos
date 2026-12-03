"""Ajuda contextual ("?" com o glossário), tour do primeiro acesso e acessibilidade (foco nas janelas, avisos
para leitor de tela). Integração com o PostgreSQL de TEST_DATABASE_URL."""
from app.paginas.comum import GLOSSARIO, ajuda
from conftest import dar_disciplina, servicos_de

COORD = {'X-Usuario-Email': 'coord@ifc.edu.br'}
FULANO = {'X-Usuario-Email': 'fulano@ifc.edu.br'}


def _app(fabrica):
    c, _ = fabrica(exigir_login=True, admins=frozenset({'admin@ifc.edu.br'}))
    s = servicos_de(c)
    s.usuarios.registrar_acesso('coord@ifc.edu.br')
    s.usuarios.adicionar_papel('coord@ifc.edu.br', 'CC', 'coordenador')
    return c, s


def test_botao_de_ajuda_e_acessivel():
    html = str(ajuda('nucleo'))
    titulo, texto = GLOSSARIO['nucleo']
    assert '<button type="button" class="ajuda-botao" aria-expanded="false"' in html
    assert f'aria-label="O que é: {titulo}"' in html and 'role="note" hidden' in html
    assert 'NDE (Núcleo Docente Estruturante)' in html and 'NDB (Núcleo Docente Básico)' in html
    # Cada botão controla o seu balão (ids únicos na mesma página)
    assert ajuda('nucleo') != ajuda('nucleo')


def test_ajuda_e_tour_em_meus_planos(fabrica):
    c, s = _app(fabrica)
    dar_disciplina(c, 'fulano@ifc.edu.br')
    html = c.get('/meus-planos', headers=FULANO).get_data(as_text=True)
    assert 'js/ajuda.js' in html and html.count('class="ajuda-botao"') >= 1
    assert '<dialog id="tour" class="tour" data-tour="meus-planos"' in html and 'data-abrir="tour"' in html
    assert 'Bem-vindo(a) a Meus planos' in html and 'Você também avalia planos' not in html  # não é do NDE/NDB
    assert 'aria-busy="true"' in html and 'id="resumo" aria-live="polite"' in html
    # Coordenação e núcleo docente ganham os passos deles
    s.usuarios.adicionar_membro('coord@ifc.edu.br', 'CC', 'nde')
    html = c.get('/meus-planos?aba=meus', headers=COORD).get_data(as_text=True)
    assert 'Você também avalia planos' in html and 'No menu <strong>Coordenação</strong>' in html
    js = c.get('/static/js/ajuda.js').get_data(as_text=True)
    assert "localStorage.setItem(chave, '1')" in js and 'd._origem.focus()' in js


def test_janela_do_lembrete_e_avisos_de_erro(fabrica):
    c, s = _app(fabrica)
    dar_disciplina(c, 'fulano@ifc.edu.br')
    html = c.get('/coordenacao?curso=CC', headers=COORD).get_data(as_text=True)
    assert 'data-abrir="lembrete" aria-haspopup="dialog"' in html and 'data-fechar>Cancelar' in html
    assert 'name="prazo" type="date" value="" autofocus' in html
    assert 'onclick="document.getElementById' not in html
    assert '<th>IA<span class="ajuda-termo">' in html
    # Aviso de erro: lido com prioridade pelo leitor de tela
    html = c.get('/coordenacao?curso=CC&aviso=lembrete_invalido', headers=COORD).get_data(as_text=True)
    assert 'class="br-message danger" role="alert"' in html
