"""Colegiado (NDE/NDB) e fluxo de revisão por e-mail (servicos/colegiado.py, servicos/correio.py e
rotas/coordenacao.py): a coordenação monta o colegiado pelo e-mail, um membro é sorteado quando a IA avalia o
plano, cada etapa gera um e-mail e a coordenação troca o revisor. Integração com o PostgreSQL de TEST_DATABASE_URL."""
import pytest

from app.armazenamento import csvsaida, historico
from app.avaliacao import pipeline
from conftest import dar_disciplina, enviar_plano, gerar_pdf, servicos_de

ADMIN = {'X-Usuario-Email': 'admin@ifc.edu.br'}
COORD = {'X-Usuario-Email': 'coord@ifc.edu.br'}
FULANO = {'X-Usuario-Email': 'fulano@ifc.edu.br'}
NDE_A = {'X-Usuario-Email': 'nde.a@ifc.edu.br'}
NDE_B = {'X-Usuario-Email': 'nde.b@ifc.edu.br'}


def _pdf(*extra):
    """PDF de plano com texto suficiente para o envio; `extra` muda o conteúdo (e o tamanho: outra versão)."""
    return gerar_pdf([f'Linha {i} do plano de ensino de teste, com texto selecionavel.' for i in range(8)] + list(extra))


def _ia_falsa(status='PENDENTE'):
    """No lugar da IA: grava na validação atual (e no CSV de sempre) o plano com este status."""
    def revalidar(cfg, andamento, nome):
        execucoes = historico.listar(cfg.historico_dir)
        execucao = execucoes[0] if execucoes else historico.criar(cfg.historico_dir)
        linhas = [l for l in csvsaida.ler_csv(execucao.csv_path) if l.get('Arquivo') != nome]
        linhas.append(csvsaida.linha_resultado(nome, '/x', {'status_geral': status}))
        csvsaida.escrever_csv(execucao.csv_path, linhas)
        csvsaida.escrever_csv(cfg.csv_path, linhas)
        historico.gravar_meta(execucao, {'finalizado_em': '2026-12-01T10:00:00', 'total': len(linhas),
                                         'processados': len(linhas), 'erro': '', 'modelo': 'm',
                                         **historico.contar(linhas)})
        andamento.finalizar()
    return revalidar


@pytest.fixture
def app(fabrica, monkeypatch):
    """App com login e SMTP (os e-mails vão para a caixa `enviados`); coord@ coordena CC (graduação: NDE)."""
    c, planos = fabrica(exigir_login=True, admins=frozenset({'admin@ifc.edu.br'}), smtp_host='smtp.teste',
                        smtp_remetente='planos@ifc.edu.br', url_publica='https://planos.teste')
    s = servicos_de(c)
    s.usuarios.registrar_acesso('coord@ifc.edu.br')
    s.usuarios.adicionar_papel('coord@ifc.edu.br', 'CC', 'coordenador')
    enviados = []
    s.colegiado.correio._executar = lambda tarefa: tarefa()
    s.colegiado.correio._entregar = enviados.extend
    s.colegiado._sortear = lambda candidatos: candidatos[0]  # sorteio previsível
    monkeypatch.setattr(pipeline, 'revalidar', _ia_falsa())
    return c, s, enviados


def _caixa(enviados, para):
    return [(m['Subject'], m.get_content()) for m in enviados if m['To'] == para]


def test_coordenacao_monta_o_colegiado_pelo_email(app):
    c, s, _ = app
    for email in ('nde.a@ifc.edu.br', 'NDE.B@ifc.edu.br '):  # ainda não entraram no sistema
        r = c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': email})
        assert 'aviso=adicionado' in r.headers['Location']
    assert 'aviso=ja_membro' in c.post('/coordenacao/colegiado', headers=COORD,
                                      data={'curso': 'CC', 'email': 'nde.a@ifc.edu.br'}).headers['Location']
    assert 'aviso=invalido' in c.post('/coordenacao/colegiado', headers=COORD,
                                     data={'curso': 'CC', 'email': 'alguem@gmail.com'}).headers['Location']
    # Graduação: o colegiado é o NDE; NDB não vale
    assert 'aviso=invalido' in c.post('/coordenacao/colegiado', headers=COORD,
                                     data={'curso': 'CC', 'email': 'x@ifc.edu.br', 'papel': 'ndb'}).headers['Location']
    assert s.usuarios.membros('CC', ('nde',)) == [('nde.a@ifc.edu.br', 'nde'), ('nde.b@ifc.edu.br', 'nde')]
    html = c.get('/coordenacao/colegiado?curso=CC', headers=COORD).get_data(as_text=True)
    assert 'nde.b@ifc.edu.br' in html and 'ainda não entrou no sistema' in html and 'NDE · Ciência da Computação' in html
    # Só a coordenação do curso (ou a administração) mexe no colegiado
    assert c.post('/coordenacao/colegiado', headers=FULANO, data={'curso': 'CC', 'email': 'y@ifc.edu.br'}).status_code == 403
    assert c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'LP', 'email': 'y@ifc.edu.br'}).status_code == 403
    r = c.post('/coordenacao/colegiado', headers=COORD,
               data={'curso': 'CC', 'email': 'nde.b@ifc.edu.br', 'papel': 'nde', 'acao': 'remover'})
    assert 'aviso=removido' in r.headers['Location'] and s.usuarios.membros('CC', ('nde',)) == [('nde.a@ifc.edu.br', 'nde')]


def test_fluxo_de_revisao_por_email(app):
    c, s, enviados = app
    for email in ('nde.a@ifc.edu.br', 'nde.b@ifc.edu.br', 'fulano@ifc.edu.br'):
        c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': email})
    oferta = dar_disciplina(c, 'fulano@ifc.edu.br')
    nome = oferta['arquivo']

    # 1. O professor envia; a IA avalia; um membro (fora o próprio docente) é sorteado e recebe o e-mail
    assert enviar_plano(c, oferta, _pdf(), cab=FULANO).status_code == 200
    assert s.colegiado.revisor_designado(nome) == 'nde.a@ifc.edu.br'
    [(assunto, texto)] = _caixa(enviados, 'nde.a@ifc.edu.br')
    assert assunto == '[Planos de Ensino] Plano para revisar: Desenvolvimento Web I (CCC0723)'
    assert 'Como membro do núcleo docente do curso (NDE)' in texto and 'por sorteio' in texto
    assert 'colegiado' not in texto and 'Avaliação automática (IA): com pendências' in texto
    assert texto.startswith('[E-mail automático') and 'Não responda a esta mensagem' in texto
    assert all(m['Auto-Submitted'] == 'auto-generated' for m in enviados)
    assert f'https://planos.teste/relatorio?arquivo={nome}#revisao' in texto
    assert _caixa(enviados, 'fulano@ifc.edu.br') == []

    # 2. Só o designado (e a coordenação) dá o parecer
    parecer = {'arquivo': nome, 'status': 'PENDENTE', 'comentario': 'Inclua o horário de atendimento.'}
    assert c.post('/revisao', headers=NDE_B, data=parecer).status_code == 403
    assert 'action="/revisao"' in c.get(f'/relatorio?arquivo={nome}', headers=NDE_A).get_data(as_text=True)
    assert c.post('/revisao', headers=NDE_A, data=parecer).status_code == 303
    [(assunto, texto)] = _caixa(enviados, 'fulano@ifc.edu.br')
    assert assunto.startswith('[Planos de Ensino] Plano com ajustes') and 'Inclua o horário de atendimento.' in texto
    assert 'Enviar nova versão' in texto and 'https://planos.teste/meus-planos' in texto

    # 3. Nova versão: volta para o mesmo revisor
    enviados.clear()
    assert enviar_plano(c, oferta, _pdf('Horario de atendimento: Planus'), cab=FULANO).status_code == 200
    [(assunto, _)] = _caixa(enviados, 'nde.a@ifc.edu.br')
    assert assunto.startswith('[Planos de Ensino] Nova versão para revisar')
    # A validação diária avalia de novo, mas não repete o aviso da mesma versão
    s.colegiado.plano_avaliado(nome, 'PENDENTE')
    assert len(enviados) == 1

    # 4. A coordenação troca o revisor; o novo é avisado e passa a ser o único do colegiado a revisar
    html = c.get('/coordenacao?curso=CC', headers=COORD).get_data(as_text=True)
    assert 'Revisor designado' in html and 'action="/coordenacao/revisor"' in html
    assert 'value="fulano@ifc.edu.br"' not in html.split('action="/coordenacao/revisor"')[1]  # docente fica de fora
    r = c.post('/coordenacao/revisor', headers=COORD, data={'arquivo': nome, 'revisor': 'nde.b@ifc.edu.br'})
    assert 'aviso=revisor' in r.headers['Location'] and s.colegiado.revisor_designado(nome) == 'nde.b@ifc.edu.br'
    [(_, texto)] = _caixa(enviados, 'nde.b@ifc.edu.br')
    assert 'pela coordenação do curso' in texto
    assert c.post('/coordenacao/revisor', headers=COORD,
                  data={'arquivo': nome, 'revisor': 'fulano@ifc.edu.br'}).headers['Location'].count('revisor_invalido')
    assert c.post('/coordenacao/revisor', headers=NDE_A, data={'arquivo': nome, 'revisor': 'nde.a@ifc.edu.br'}).status_code == 403
    assert c.post('/revisao', headers=NDE_A, data={'arquivo': nome, 'status': 'OK'}).status_code == 403

    # 5. Aprovado: o professor é avisado para assinar com o gov.br
    enviados.clear()
    assert c.post('/revisao', headers=NDE_B, data={'arquivo': nome, 'status': 'OK', 'comentario': 'ok'}).status_code == 303
    [(assunto, texto)] = _caixa(enviados, 'fulano@ifc.edu.br')
    assert assunto.startswith('[Planos de Ensino] Plano aprovado') and 'gov.br' in texto


def test_membro_retirado_tem_os_planos_sorteados_de_novo(app):
    c, s, enviados = app
    for email in ('nde.a@ifc.edu.br', 'nde.b@ifc.edu.br'):
        c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': email})
    oferta = dar_disciplina(c, 'fulano@ifc.edu.br')
    enviar_plano(c, oferta, _pdf(), cab=FULANO)
    assert s.colegiado.revisor_designado(oferta['arquivo']) == 'nde.a@ifc.edu.br'
    c.post('/coordenacao/colegiado', headers=COORD,
           data={'curso': 'CC', 'email': 'nde.a@ifc.edu.br', 'papel': 'nde', 'acao': 'remover'})
    assert s.colegiado.revisor_designado(oferta['arquivo']) == 'nde.b@ifc.edu.br'
    assert _caixa(enviados, 'nde.b@ifc.edu.br')


def test_sorteio_divide_os_planos_entre_os_membros(app):
    c, s, _ = app
    for email in ('nde.a@ifc.edu.br', 'nde.b@ifc.edu.br'):
        c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': email})
    revisores = []
    for i, codigo in enumerate(('CCC0723', 'CCC0724', 'CCC0725')):
        oferta = dar_disciplina(c, 'fulano@ifc.edu.br', codigo=codigo, nome=f'Disciplina {i}')
        enviar_plano(c, oferta, _pdf(f'Plano {i}'), cab=FULANO)
        revisores.append(s.colegiado.revisor_designado(oferta['arquivo']))
    assert revisores == ['nde.a@ifc.edu.br', 'nde.b@ifc.edu.br', 'nde.a@ifc.edu.br']  # o de menos pendentes


def test_sem_membros_a_coordenacao_e_avisada(app):
    c, s, enviados = app
    oferta = dar_disciplina(c, 'fulano@ifc.edu.br')
    enviar_plano(c, oferta, _pdf(), cab=FULANO)
    assert s.colegiado.revisor_designado(oferta['arquivo']) is None
    [(assunto, texto)] = _caixa(enviados, 'coord@ifc.edu.br')
    assert assunto.startswith('[Planos de Ensino] Plano sem revisor') and '/coordenacao/colegiado' in texto
    assert 'núcleo docente do curso (NDE)' in texto and 'colegiado está' not in texto


def test_sem_smtp_nada_e_enviado(fabrica):
    from app.servicos.correio import Correio
    c, _ = fabrica()
    correio = Correio(servicos_de(c).cfg)
    assert not correio.ativo and correio.enviar('a@ifc.edu.br', 'Assunto', 'Texto') == 0


def test_inclusao_sugere_usuarios_e_docentes(app):
    """O campo de e-mail sugere quem já usa o sistema e os docentes vinculados (mesmo sem acesso), fora os membros."""
    import re
    c, s, _ = app
    s.usuarios.registrar_acesso('maria.silva@ifc.edu.br', 'Maria Silva')
    s.usuarios.registrar_acesso('externo@gmail.com', 'Externo')
    dar_disciplina(c, 'novo.docente@ifc.edu.br')  # docente vinculado que ainda não entrou
    c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': 'nde.a@ifc.edu.br'})
    html = c.get('/coordenacao/colegiado?curso=CC', headers=COORD).get_data(as_text=True)
    lista = html.split('<datalist id="pessoas">')[1].split('</datalist>')[0]
    sugeridos = re.findall(r'<option value="([^"]+)">([^<]*)</option>', lista)
    assert ('maria.silva@ifc.edu.br', 'Maria Silva') in sugeridos
    assert ('novo.docente@ifc.edu.br', 'ainda não entrou no sistema') in sugeridos
    emails = [e for e, _ in sugeridos]
    assert 'nde.a@ifc.edu.br' not in emails and 'externo@gmail.com' not in emails  # já membro; fora do domínio
    assert 'list="pessoas"' in html


def test_coordenacao_sem_planos_mostra_os_primeiros_passos(app):
    c, s, _ = app
    html = c.get('/coordenacao', headers=COORD).get_data(as_text=True)
    assert 'Primeiros passos' in html and 'Monte o NDE do curso' in html and 'Nenhum membro ainda' in html
    assert 'href="/coordenacao/colegiado?curso=CC"' in html and 'Nenhum período planejado' in html
    assert 'href="/disciplinas/novo?curso=CC"' in html and 'class="br-card escolha"' not in html  # sem card vazio
    # Com o colegiado e as disciplinas publicadas (com docente), os passos ficam feitos
    c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': 'nde.a@ifc.edu.br'})
    dar_disciplina(c, 'fulano@ifc.edu.br')
    html = c.get('/coordenacao', headers=COORD).get_data(as_text=True)
    assert '1 membro' in html and '2026.2 publicado (1 disciplina)' in html
    assert 'Todas as disciplinas têm docente' in html and '0 de 1 planos enviados' in html
    assert html.count('class="feito"') == 3


def test_meus_planos_guia_o_professor_sem_disciplinas(app):
    c, _, _ = app
    html = c.get('/meus-planos', headers=FULANO).get_data(as_text=True)
    assert 'Primeiros passos' in html and 'A coordenação vincula você às disciplinas' in html
    assert 'Você assina com o gov.br' in html and '<section class="br-card" hidden>' in html
    assert 'aviso-colegiado' not in html  # não é do NDE/NDB
    dar_disciplina(c, 'fulano@ifc.edu.br')  # com disciplina publicada, a lista aparece e o guia sai
    html = c.get('/meus-planos', headers=FULANO).get_data(as_text=True)
    assert 'Primeiros passos' not in html and '<section class="br-card" hidden>' not in html


def test_meus_planos_avisa_o_membro_do_colegiado_e_lista_o_que_revisar(app):
    c, s, _ = app
    c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': 'nde.a@ifc.edu.br'})
    html = c.get('/meus-planos', headers=NDE_A).get_data(as_text=True)
    assert 'NDE de Ciência da Computação' in html and 'sorteado(a)' in html
    assert 'Nenhum plano aguardando o seu parecer' in html
    oferta = dar_disciplina(c, 'fulano@ifc.edu.br')
    enviar_plano(c, oferta, _pdf(), cab=FULANO)
    html = c.get('/meus-planos', headers=NDE_A).get_data(as_text=True)
    assert 'Aguardando o seu parecer' in html and 'Desenvolvimento Web I (CCC0723)' in html
    assert f'href="/relatorio?arquivo={oferta["arquivo"]}#revisao"' in html
    # Com o parecer dado, o plano continua na lista do revisor, que pode alterá-lo
    c.post('/revisao', headers=NDE_A, data={'arquivo': oferta['arquivo'], 'status': 'PENDENTE', 'comentario': 'Ajuste.'})
    html = c.get('/meus-planos', headers=NDE_A).get_data(as_text=True)
    assert 'Nenhum plano aguardando o seu parecer' in html and 'Avaliados por você' in html
    assert 'Ajustes necessários' in html and 'Alterar parecer' in html
    r = c.post('/revisao', headers=NDE_A, data={'arquivo': oferta['arquivo'], 'status': 'OK', 'comentario': 'ok'})
    assert r.status_code == 303 and s.revisao.vigente(oferta['arquivo'])['status'] == 'OK'
    assert '>Aprovado<' in c.get('/meus-planos', headers=NDE_A).get_data(as_text=True)
    # O docente envia uma nova versão: volta para "aguardando", marcada como nova versão
    enviar_plano(c, oferta, _pdf('Nova versao'), cab=FULANO)
    html = c.get('/meus-planos', headers=NDE_A).get_data(as_text=True)
    assert 'Aguardando o seu parecer' in html and 'nova versão enviada pelo docente' in html
    assert 'Avaliados por você' not in html


def test_professor_que_e_do_nde_ve_abas_periodo_e_historico(app):
    """Docente e membro do NDE: abas separadas; os avaliados só do período escolhido; histórico por plano."""
    c, s, _ = app
    BELTRANO = {'X-Usuario-Email': 'beltrano@ifc.edu.br'}
    c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': 'fulano@ifc.edu.br'})
    dar_disciplina(c, 'fulano@ifc.edu.br', codigo='CCC0701', nome='Algoritmos')  # fulano também é docente
    atual = dar_disciplina(c, 'beltrano@ifc.edu.br', codigo='CCC0723', nome='Desenvolvimento Web I')
    antigo = dar_disciplina(c, 'beltrano@ifc.edu.br', codigo='CCC0724', nome='Banco de Dados', periodo='2025.1')
    for oferta in (atual, antigo):
        enviar_plano(c, oferta, _pdf(oferta['nome']), cab=BELTRANO)
        assert s.colegiado.revisor_designado(oferta['arquivo']) == 'fulano@ifc.edu.br'

    html = c.get('/meus-planos', headers=FULANO).get_data(as_text=True)
    assert 'class="abas-meus"' in html and 'Avaliar planos' in html and 'title="Aguardando o seu parecer">2<' in html
    assert '<div class="aba-docente">' in html  # com disciplina, abre na aba de docente
    assert 'Aguardando o seu parecer <span' not in html

    # Ajustes, nova versão e aprovação: o histórico guarda os dois pareceres, por versão
    c.post('/revisao', headers=FULANO, data={'arquivo': atual['arquivo'], 'status': 'PENDENTE', 'comentario': 'Inclua o cronograma.'})
    enviar_plano(c, atual, _pdf('Com cronograma'), cab=BELTRANO)
    c.post('/revisao', headers=FULANO, data={'arquivo': atual['arquivo'], 'status': 'OK', 'comentario': 'Completo.'})
    c.post('/revisao', headers=FULANO, data={'arquivo': antigo['arquivo'], 'status': 'OK', 'comentario': 'ok'})

    html = c.get('/meus-planos?aba=avaliar', headers=FULANO).get_data(as_text=True)
    assert '<div class="aba-docente" hidden>' in html and 'Nenhum plano aguardando o seu parecer' in html
    assert 'Desenvolvimento Web I' in html and 'Banco de Dados' not in html  # só o período atual
    assert 'Histórico de avaliações (2)' in html
    historico = html.split('Histórico de avaliações (2)')[1]
    assert historico.index('Versão 2') < historico.index('Versão 1')  # o mais recente primeiro
    assert 'Inclua o cronograma.' in historico and 'por você' in historico
    html = c.get('/meus-planos?aba=avaliar&periodo=2025.1', headers=FULANO).get_data(as_text=True)
    assert 'Banco de Dados' in html and 'Desenvolvimento Web I' not in html
    html = c.get('/meus-planos?aba=avaliar&periodo=todos', headers=FULANO).get_data(as_text=True)
    assert 'Banco de Dados' in html and 'Desenvolvimento Web I' in html

    # A coordenação troca o revisor: o plano que ele avaliou continua visível, só para consulta
    c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': 'nde.a@ifc.edu.br'})
    enviar_plano(c, atual, _pdf('Versao 3'), cab=BELTRANO)
    c.post('/coordenacao/revisor', headers=COORD, data={'arquivo': atual['arquivo'], 'revisor': 'nde.a@ifc.edu.br'})
    html = c.get('/meus-planos?aba=avaliar', headers=FULANO).get_data(as_text=True)
    assert 'revisão com outro membro' in html and 'Histórico de avaliações (2)' in html
