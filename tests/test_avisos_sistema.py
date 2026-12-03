"""Central de notificações (o sino do cabeçalho): os avisos chegam a cada pessoa dentro do sistema, mesmo sem
servidor de e-mail ou com o e-mail desligado pela coordenação. Integração com o PostgreSQL de TEST_DATABASE_URL."""
from conftest import servicos_de

COORD = {'X-Usuario-Email': 'coord@ifc.edu.br'}
FULANO = {'X-Usuario-Email': 'fulano@ifc.edu.br'}
BELTRANO = {'X-Usuario-Email': 'beltrano@ifc.edu.br'}


def _publicar(fabrica, **opcoes):
    """Sem SMTP: a coordenação de CC publica um período com uma disciplina de fulano."""
    c, _ = fabrica(exigir_login=True, admins=frozenset({'admin@ifc.edu.br'}), **opcoes)
    s = servicos_de(c)
    s.usuarios.registrar_acesso('coord@ifc.edu.br')
    s.usuarios.adicionar_papel('coord@ifc.edu.br', 'CC', 'coordenador')
    s.disciplinas.criar_planejamento('CC', '2027.1', 'coord@ifc.edu.br')
    o = s.disciplinas.ofertas.criar('CC', '2027.1', 'Desenvolvimento Web I', 'CCC0723', 60, 4, '01')
    s.disciplinas.ofertas.definir_docentes(o['id'], ['fulano@ifc.edu.br'])
    c.post('/disciplinas/CC/2027.1/publicar', headers=COORD, data={'confirmo': '1'})
    return c, s


def test_aviso_chega_ao_sino_sem_servidor_de_email(fabrica):
    c, s = _publicar(fabrica)
    assert not s.colegiado.correio.ativo  # nenhum e-mail sai...
    [aviso] = s.caixa.da_pessoa('fulano@ifc.edu.br')  # ...mas o aviso chega
    assert aviso['titulo'] == 'Disciplinas de 1º semestre de 2027 · Ciência da Computação'
    assert 'você está vinculado(a) como docente' in aviso['resumo'] and aviso['link'] == '/meus-planos'
    html = c.get('/meus-planos', headers=FULANO).get_data(as_text=True)
    assert '<details class="sino">' in html and 'aria-label="Avisos: 1 não lido"' in html
    assert 'class="sino-contagem" aria-hidden="true">1<' in html and f'href="/avisos/{aviso["id"]}"' in html


def test_abrir_aviso_marca_como_lido_e_leva_a_pagina(fabrica):
    c, s = _publicar(fabrica)
    [aviso] = s.caixa.da_pessoa('fulano@ifc.edu.br')
    assert c.get(f'/avisos/{aviso["id"]}', headers=BELTRANO).status_code == 404  # o aviso de outra pessoa, não
    r = c.get(f'/avisos/{aviso["id"]}', headers=FULANO)
    assert r.status_code == 302 and r.headers['Location'] == '/meus-planos'
    assert s.caixa.nao_lidos('fulano@ifc.edu.br') == 0
    html = c.get('/avisos', headers=FULANO).get_data(as_text=True)
    assert 'Disciplinas de 1º semestre de 2027' in html and '· lido' in html
    assert 'class="sino-contagem"' not in html


def test_marcar_todos_como_lidos(fabrica):
    c, s = _publicar(fabrica)
    s.caixa.criar(['fulano@ifc.edu.br'], 'parecer', 'Plano aprovado: Web I', 'Aprovado.', '/meus-planos')
    assert s.caixa.nao_lidos('fulano@ifc.edu.br') == 2
    r = c.post('/avisos/lidos', headers=FULANO, data={'rd': '/meus-planos?aba=meus'})
    assert r.status_code == 303 and r.headers['Location'] == '/meus-planos?aba=meus'
    assert s.caixa.nao_lidos('fulano@ifc.edu.br') == 0
    assert c.post('/avisos/lidos', headers={**FULANO, 'Origin': 'https://outro.site'}).status_code == 403


def test_email_desligado_ainda_avisa_no_sistema(fabrica):
    c, s = _publicar(fabrica)
    s.config_emails.salvar('CC', [], 'coord@ifc.edu.br')  # todos os e-mails do curso desligados
    o = s.disciplinas.ofertas.criar('CC', '2027.1', 'Banco de Dados I', 'CCC0715', 60, 3, '01')
    c.post(f'/disciplinas/{o["id"]}/docentes', headers=COORD, data={'docentes': 'beltrano@ifc.edu.br'})
    [aviso] = s.caixa.da_pessoa('beltrano@ifc.edu.br')  # incluído depois da publicação: avisado no sistema
    assert aviso['titulo'].startswith('Disciplinas de 1º semestre de 2027')
    [registro] = s.notificacoes.de_ofertas([o['id']])[o['id']]
    assert registro['situacao'] == 'desligado'  # o e-mail não saiu, e o histórico diz isso


def test_limpeza_automatica_da_caixa(fabrica):
    from datetime import datetime, timedelta
    c, s = _publicar(fabrica)  # fulano tem um aviso (não lido)
    s.caixa.criar(['fulano@ifc.edu.br'], 'parecer', 'Plano aprovado', '', '/meus-planos')
    lido = s.caixa.da_pessoa('fulano@ifc.edu.br')[0]
    s.caixa.marcar_lido(lido['id'], 'fulano@ifc.edu.br')
    agora = datetime.now()
    assert s.colegiado.limpar_avisos(agora + timedelta(days=100)) == 0  # nada antigo ainda
    # Lidos há mais de 180 dias saem; o não lido fica
    assert s.colegiado.limpar_avisos(agora + timedelta(days=200)) == 1
    [restante] = s.caixa.da_pessoa('fulano@ifc.edu.br')
    assert restante['lido_em'] is None
    # Com mais de 365 dias, sai mesmo sem ter sido lido
    assert s.colegiado.limpar_avisos(agora + timedelta(days=400)) == 1
    assert s.caixa.da_pessoa('fulano@ifc.edu.br') == []


def test_prazos_da_limpeza_vem_da_configuracao(fabrica):
    from datetime import datetime, timedelta
    c, s = _publicar(fabrica, avisos_lidos_dias=7, avisos_max_dias=30)
    s.caixa.marcar_todos('fulano@ifc.edu.br')
    assert s.colegiado.limpar_avisos(datetime.now() + timedelta(days=8)) == 1
