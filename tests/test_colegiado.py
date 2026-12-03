"""Colegiado (NDE/NDB) e fluxo de revisão por e-mail (servicos/colegiado.py, servicos/correio.py e
rotas/coordenacao.py): a coordenação monta o colegiado pelo e-mail, um membro é sorteado quando a IA avalia o
plano, cada etapa gera um e-mail e a coordenação troca o revisor. Integração com o PostgreSQL de TEST_DATABASE_URL."""
import pytest

from datetime import datetime

from app.armazenamento import csvsaida, detalhes, historico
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
        # Como a IA de verdade: os detalhes dizem quando o PDF atual foi validado
        detalhes.salvar(execucao.detalhes_dir, nome, {'texto': '', 'validado_em': datetime.now().isoformat(timespec='seconds')})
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
    assert 'Núcleo docente (NDE/NDB)</a>' in html and 'Colegiado' not in html  # termo da tela: núcleo docente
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
    assert f'https://planos.teste/relatorio?arquivo={nome}&modo=revisao#revisao' in texto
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
    assert '<th>Revisor<span class="ajuda-termo">' in html and 'action="/coordenacao/revisor"' in html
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
    # Com uma disciplina publicada, o guia dá lugar ao andamento do período, mesmo sem nenhum plano enviado
    assert 'Primeiros passos' not in html and '<strong>0</strong> de 1 plano enviado' in html
    assert 'etapa-aguardando_envio">Aguardando envio<' in html and 'Lembrar quem não enviou (1)' in html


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
    assert f'href="/relatorio?arquivo={oferta["arquivo"]}&modo=revisao#revisao"' in html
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

    html = c.get('/meus-planos?aba=avaliar', headers=FULANO).get_data(as_text=True).split('<main')[1]  # sem o sino
    assert '<div class="aba-docente" hidden>' in html and 'Nenhum plano aguardando o seu parecer' in html
    assert 'Desenvolvimento Web I' in html and 'Banco de Dados' not in html  # só o período atual
    assert 'Histórico de avaliações (2)' in html
    historico = html.split('Histórico de avaliações (2)')[1]
    assert historico.index('Versão 2') < historico.index('Versão 1')  # o mais recente primeiro
    assert 'Inclua o cronograma.' in historico and 'por você' in historico
    html = c.get('/meus-planos?aba=avaliar&periodo=2025.1', headers=FULANO).get_data(as_text=True).split('<main')[1]
    assert 'Banco de Dados' in html and 'Desenvolvimento Web I' not in html
    html = c.get('/meus-planos?aba=avaliar&periodo=todos', headers=FULANO).get_data(as_text=True)
    assert 'Banco de Dados' in html and 'Desenvolvimento Web I' in html

    # A coordenação troca o revisor: o plano que ele avaliou continua visível, só para consulta
    c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': 'nde.a@ifc.edu.br'})
    enviar_plano(c, atual, _pdf('Versao 3'), cab=BELTRANO)
    c.post('/coordenacao/revisor', headers=COORD, data={'arquivo': atual['arquivo'], 'revisor': 'nde.a@ifc.edu.br'})
    html = c.get('/meus-planos?aba=avaliar', headers=FULANO).get_data(as_text=True)
    assert 'revisão com outro membro' in html and 'Histórico de avaliações (2)' in html


def _planejar(s, periodo='2027.1', docentes=('fulano@ifc.edu.br',), nome='Desenvolvimento Web I', codigo='CCC0723'):
    """Planejamento em rascunho de CC com uma disciplina e os docentes dela; devolve a oferta."""
    s.disciplinas.criar_planejamento('CC', periodo, 'coord@ifc.edu.br')
    o = s.disciplinas.ofertas.criar('CC', periodo, nome, codigo, 60, 4, '01')
    s.disciplinas.ofertas.definir_docentes(o['id'], list(docentes))
    return o


def test_publicar_avisa_os_docentes_por_email(app):
    c, s, enviados = app
    _planejar(s)
    r = c.post('/disciplinas/CC/2027.1/publicar', headers=COORD, data={'confirmo': '1'})
    assert r.status_code in (302, 303)
    [(assunto, texto)] = _caixa(enviados, 'fulano@ifc.edu.br')
    assert assunto == '[Planos de Ensino] Disciplinas de 1º semestre de 2027 · Ciência da Computação'
    assert '- Desenvolvimento Web I (CCC0723) · Turma 01' in texto and 'https://planos.teste/meus-planos' in texto
    assert texto.startswith('[E-mail automático')
    # Docente incluído depois da publicação: só ele recebe
    enviados.clear()
    o = s.disciplinas.ofertas.listar(curso='CC', periodo='2027.1')[0]
    c.post(f'/disciplinas/{o["id"]}/docentes', headers=COORD, data={'docentes': 'fulano@ifc.edu.br, beltrano@ifc.edu.br'})
    assert [m['To'] for m in enviados] == ['beltrano@ifc.edu.br']


def test_lembrete_aos_docentes_sem_plano(app):
    c, s, enviados = app
    sem = _planejar(s, docentes=('fulano@ifc.edu.br',))
    com = s.disciplinas.ofertas.criar('CC', '2027.1', 'Banco de Dados', 'CCC0721', 60, 4, '01')
    s.disciplinas.ofertas.definir_docentes(com['id'], ['beltrano@ifc.edu.br'])
    c.post('/disciplinas/CC/2027.1/publicar', headers=COORD, data={'confirmo': '1'})
    enviar_plano(c, s.disciplinas.ofertas.obter(com['id']), _pdf(), cab={'X-Usuario-Email': 'beltrano@ifc.edu.br'})
    enviados.clear()

    html = c.get('/coordenacao?curso=CC&periodo=2027.1', headers=COORD).get_data(as_text=True)
    assert 'Lembrar quem não enviou (1)' in html and '<dialog id="lembrete"' in html
    assert 'Lembrete: envie os planos de 1º semestre de 2027 · Ciência da Computação' in html  # assunto padrão
    assert 'até {prazo}' in html and '{disciplinas}' in html
    dados = {'curso': 'CC', 'periodo': '2027.1', 'prazo': '2027-03-15', 'assunto': 'Planos de {curso}',
             'mensagem': 'Prezado(a) {nome}, faltam: {disciplinas}. Prazo: {prazo}.'}
    assert c.post('/coordenacao/lembrete', headers=FULANO, data=dados).status_code == 403
    assert 'aviso=lembrete_invalido' in c.post('/coordenacao/lembrete', headers=COORD,
                                               data={**dados, 'mensagem': ' '}).headers['Location']
    r = c.post('/coordenacao/lembrete', headers=COORD, data=dados)
    assert 'aviso=lembrete' in r.headers['Location'] and 'n=1' in r.headers['Location']
    [(assunto, texto)] = _caixa(enviados, 'fulano@ifc.edu.br')  # beltrano já enviou
    assert assunto == 'Planos de Ciência da Computação'
    assert 'Prezado(a) fulano@ifc.edu.br, faltam: - Desenvolvimento Web I (CCC0723) · Turma 01. Prazo: 15/03/2027.' in texto
    assert texto.startswith('[E-mail automático')
    html = c.get('/coordenacao?curso=CC&periodo=2027.1', headers=COORD).get_data(as_text=True)
    assert 'prazo para o envio dos planos: <strong>15/03/2027</strong>' in html
    # Um lembrete por dia em cada período
    assert 'Lembrete enviado hoje às' in html and '<dialog id="lembrete"' not in html
    enviados.clear()
    assert 'aviso=lembrete_hoje' in c.post('/coordenacao/lembrete', headers=COORD, data=dados).headers['Location']
    assert enviados == []


def test_periodo_sem_planos_e_filtro_por_etapa(app):
    c, s, _ = app
    _planejar(s, periodo='2027.1')  # rascunho, sem plano nenhum
    html = c.get('/coordenacao?curso=CC&periodo=2027.1', headers=COORD).get_data(as_text=True)
    assert '<option value="2027.1" selected>1º semestre de 2027 · rascunho</option>' in html
    assert 'está em <strong>rascunho</strong>' in html and 'Aguardando envio' in html
    html = c.get('/coordenacao?curso=CC&periodo=2027.1&etapa=assinado', headers=COORD).get_data(as_text=True)
    assert 'Nenhum plano nesta etapa.' in html and 'etapa-card ativa' in html


def test_revisor_que_comecou_fica_com_o_plano(app):
    c, s, enviados = app
    for email in ('nde.a@ifc.edu.br', 'nde.b@ifc.edu.br'):
        c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': email})
    oferta = dar_disciplina(c, 'fulano@ifc.edu.br')
    nome = oferta['arquivo']
    enviar_plano(c, oferta, _pdf(), cab=FULANO)
    c.post('/revisao', headers=NDE_A, data={'arquivo': nome, 'status': 'PENDENTE', 'comentario': 'Ajuste.'})
    # nde.a sai do NDE depois de começar: o plano continua com ele, inclusive na nova versão
    c.post('/coordenacao/colegiado', headers=COORD,
           data={'curso': 'CC', 'email': 'nde.a@ifc.edu.br', 'papel': 'nde', 'acao': 'remover'})
    assert s.colegiado.revisor_designado(nome) == 'nde.a@ifc.edu.br'
    enviados.clear()
    enviar_plano(c, oferta, _pdf('Corrigido'), cab=FULANO)
    assert s.colegiado.revisor_designado(nome) == 'nde.a@ifc.edu.br'
    [(assunto, _)] = _caixa(enviados, 'nde.a@ifc.edu.br')
    assert assunto.startswith('[Planos de Ensino] Nova versão para revisar')
    assert c.post('/revisao', headers=NDE_B, data={'arquivo': nome, 'status': 'OK'}).status_code == 403
    assert c.post('/revisao', headers=NDE_A, data={'arquivo': nome, 'status': 'OK', 'comentario': 'ok'}).status_code == 303
    # Só a coordenação troca
    c.post('/coordenacao/revisor', headers=COORD, data={'arquivo': nome, 'revisor': 'nde.b@ifc.edu.br'})
    assert s.colegiado.revisor_designado(nome) == 'nde.b@ifc.edu.br'


def test_coordenacao_liga_e_desliga_os_emails_do_curso(app):
    c, s, enviados = app
    html = c.get('/coordenacao/emails?curso=CC', headers=COORD).get_data(as_text=True)
    assert html.count('name="ligado"') == 6 and html.count(' checked') == 6  # todos ligados por padrão
    assert c.post('/coordenacao/emails', headers=FULANO, data={'curso': 'CC'}).status_code == 403
    # Só o e-mail de parecer fica ligado
    r = c.post('/coordenacao/emails', headers=COORD, data={'curso': 'CC', 'ligado': ['parecer']})
    assert 'aviso=emails' in r.headers['Location']
    assert s.config_emails.obter('CC')['desligados'] == {'publicacao', 'lembrete', 'revisor', 'lembrete_revisor', 'sem_revisor'}

    _planejar(s)
    c.post('/disciplinas/CC/2027.1/publicar', headers=COORD, data={'confirmo': '1'})
    assert enviados == []  # publicação desligada
    c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': 'nde.a@ifc.edu.br'})
    oferta = dar_disciplina(c, 'fulano@ifc.edu.br')
    enviar_plano(c, oferta, _pdf(), cab=FULANO)
    assert s.colegiado.revisor_designado(oferta['arquivo']) == 'nde.a@ifc.edu.br'  # o sorteio continua
    assert enviados == []  # mas o e-mail ao revisor não sai
    c.post('/revisao', headers=NDE_A, data={'arquivo': oferta['arquivo'], 'status': 'OK', 'comentario': 'ok'})
    assert [m['To'] for m in enviados] == ['fulano@ifc.edu.br']  # parecer continua ligado
    r = c.post('/coordenacao/lembrete', headers=COORD, data={'curso': 'CC', 'periodo': '2027.1', 'assunto': 'a',
                                                             'mensagem': 'b'})
    assert 'aviso=lembrete_sistema' in r.headers['Location']  # e-mail desligado: o lembrete vai só para o sino
    assert enviados[-1]['To'] == 'fulano@ifc.edu.br'  # (o último e-mail ainda é o do parecer)
    assert any(a['tipo'] == 'lembrete' for a in s.caixa.da_pessoa('fulano@ifc.edu.br'))


def test_lista_do_professor_traz_etapa_e_prazo(app):
    c, s, _ = app
    oferta = dar_disciplina(c, 'fulano@ifc.edu.br')
    s.disciplinas.ofertas.alterar_planejamento('CC', '2026.2', prazo='2026-12-20')
    [p] = c.get('/meus-planos/lista', headers=FULANO).json['planos']
    assert p['fluxo'] == 'aguardando_envio' and p['prazo'] == '2026-12-20'
    enviar_plano(c, oferta, _pdf(), cab=FULANO)  # a IA falsa avalia na hora
    [p] = c.get('/meus-planos/lista', headers=FULANO).json['planos']
    assert p['fluxo'] == 'aguardando_revisao'
    c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': 'nde.a@ifc.edu.br'})
    c.post('/revisao', headers=COORD, data={'arquivo': oferta['arquivo'], 'status': 'PENDENTE', 'comentario': 'Ajuste.'})
    assert c.get('/meus-planos/lista', headers=FULANO).json['planos'][0]['fluxo'] == 'ajustes'
    js = c.get('/static/js/meus_planos.js').get_data(as_text=True)
    assert 'function linhaDoTempo(p)' in js and 'function textoPrazo(prazo)' in js
    assert 'id="prazo"' in c.get('/meus-planos', headers=FULANO).get_data(as_text=True)


def test_coordenacao_mostra_tempo_na_etapa_e_prazo_encerrado(app):
    c, s, _ = app
    dar_disciplina(c, 'fulano@ifc.edu.br')
    # Publicado há tempo e com o prazo já vencido: parado e atrasado
    s.disciplinas.ofertas.alterar_planejamento('CC', '2026.2', publicado_em='2026-01-05T10:00:00', prazo='2026-02-01')
    html = c.get('/coordenacao?curso=CC&periodo=2026.2', headers=COORD).get_data(as_text=True)
    assert '<th>Na etapa há</th>' in html and 'class="dias parado"' in html and 'Prazo encerrado' in html
    assert '1 parado há 7 dias ou mais' in html and '1 sem plano após o prazo' in html
    assert 'ordem=parado' in html
    html = c.get('/coordenacao?curso=CC&periodo=2026.2&ordem=parado', headers=COORD).get_data(as_text=True)
    assert 'Há mais tempo na mesma etapa primeiro' in html


def test_revisao_lado_a_lado_com_checklist(app):
    c, s, _ = app
    c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': 'nde.a@ifc.edu.br'})
    oferta = dar_disciplina(c, 'fulano@ifc.edu.br')
    enviar_plano(c, oferta, _pdf(), cab=FULANO)
    nome = oferta['arquivo']
    html = c.get(f'/relatorio?arquivo={nome}&modo=revisao', headers=NDE_A).get_data(as_text=True)
    assert 'class="revisao-lado-a-lado"' in html and '<iframe src="' in html
    assert 'name="modo" value="revisao"' in html and 'id="inserir-ajustes"' in html and 'class="item-ajuste"' in html
    # O PDF pode aparecer num iframe desta aplicação (de outros sites, não)
    assert c.get(f'/pdf?arquivo={nome}', headers=NDE_A).headers['X-Frame-Options'] == 'SAMEORIGIN'
    assert c.get('/meus-planos', headers=NDE_A).headers['X-Frame-Options'] == 'DENY'
    # Quem não revisa vê o relatório normal
    html = c.get(f'/relatorio?arquivo={nome}&modo=revisao', headers=COORD.copy() | {'X-Usuario-Email': 'nde.b@ifc.edu.br'})
    assert 'revisao-lado-a-lado' not in html.get_data(as_text=True)
    # Depois do parecer, continua na revisão lado a lado
    r = c.post('/revisao', headers=NDE_A, data={'arquivo': nome, 'status': 'OK', 'comentario': 'ok', 'modo': 'revisao'})
    assert '&modo=revisao#revisao' in r.headers['Location']
    js = c.get('/static/js/relatorio.js').get_data(as_text=True)
    assert "getElementById('inserir-ajustes')" in js


def test_lembrete_automatico_ao_revisor(app):
    from datetime import datetime, timedelta
    c, s, enviados = app
    c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': 'nde.a@ifc.edu.br'})
    oferta = dar_disciplina(c, 'fulano@ifc.edu.br')
    enviar_plano(c, oferta, _pdf(), cab=FULANO)
    enviados.clear()
    agora = datetime.now()
    assert s.colegiado.lembrar_revisores(agora + timedelta(days=2)) == 0  # ainda dentro do prazo (3 dias)
    assert s.colegiado.lembrar_revisores(agora + timedelta(days=4)) == 1
    [(assunto, texto)] = _caixa(enviados, 'nde.a@ifc.edu.br')
    assert assunto.startswith('[Planos de Ensino] Lembrete: plano aguardando o seu parecer')
    assert 'há 4 dias' in texto and '&modo=revisao#revisao' in texto and texto.startswith('[E-mail automático')
    assert s.colegiado.lembrar_revisores(agora + timedelta(days=5)) == 0  # um lembrete a cada 3 dias
    assert s.colegiado.lembrar_revisores(agora + timedelta(days=8)) == 1
    # E-mail desligado pela coordenação: o lembrete vai só para o sino do sistema
    c.post('/coordenacao/emails', headers=COORD, data={'curso': 'CC', 'ligado': ['revisor', 'parecer']})
    enviados.clear()
    assert s.colegiado.lembrar_revisores(agora + timedelta(days=20)) == 1 and enviados == []
    assert s.caixa.da_pessoa('nde.a@ifc.edu.br')[0]['titulo'].startswith('Lembrete: plano aguardando o seu parecer')
    # Com o parecer dado, nada mais a lembrar
    c.post('/coordenacao/emails', headers=COORD, data={'curso': 'CC', 'ligado': ['lembrete_revisor']})
    c.post('/revisao', headers=NDE_A, data={'arquivo': oferta['arquivo'], 'status': 'OK', 'comentario': 'ok'})
    assert s.colegiado.lembrar_revisores(agora + timedelta(days=40)) == 0


def test_historico_de_avisos_por_plano(app):
    c, s, _ = app
    oferta = _planejar(s)
    c.post('/disciplinas/CC/2027.1/publicar', headers=COORD, data={'confirmo': '1'})
    c.post('/coordenacao/lembrete', headers=COORD, data={'curso': 'CC', 'periodo': '2027.1', 'prazo': '2027-03-10',
                                                         'assunto': 'Lembrete', 'mensagem': 'Envie, {nome}.'})
    c.post('/coordenacao/emails', headers=COORD, data={'curso': 'CC', 'ligado': ['publicacao', 'lembrete']})  # sem revisor
    c.post('/coordenacao/colegiado', headers=COORD, data={'curso': 'CC', 'email': 'nde.a@ifc.edu.br'})
    enviar_plano(c, s.disciplinas.ofertas.obter(oferta['id']), _pdf(), cab=FULANO)
    avisos = s.notificacoes.de_ofertas([oferta['id']])[oferta['id']]
    assert [(a['tipo'], a['destinatario'], a['situacao']) for a in avisos] == [
        ('revisor', 'nde.a@ifc.edu.br', 'desligado'),
        ('lembrete', 'fulano@ifc.edu.br', 'enviado'),
        ('publicacao', 'fulano@ifc.edu.br', 'enviado')]
    assert avisos[1]['por'] == 'coord@ifc.edu.br'
    html = c.get('/coordenacao?curso=CC&periodo=2027.1', headers=COORD).get_data(as_text=True)
    assert 'Avisos (3)' in html and 'Disciplinas publicadas</strong> para fulano@ifc.edu.br' in html
    assert 'Não enviado: desligado pela coordenação' in html and 'enviado por coord@ifc.edu.br' in html


def test_historico_sem_smtp(fabrica):
    c, _ = fabrica(exigir_login=True, admins=frozenset({'admin@ifc.edu.br'}))
    s = servicos_de(c)
    s.usuarios.registrar_acesso('coord@ifc.edu.br')
    s.usuarios.adicionar_papel('coord@ifc.edu.br', 'CC', 'coordenador')
    oferta = _planejar(s)
    c.post('/disciplinas/CC/2027.1/publicar', headers=COORD, data={'confirmo': '1'})
    [aviso] = s.notificacoes.de_ofertas([oferta['id']])[oferta['id']]
    assert aviso['situacao'] == 'sem_smtp' and 'servidor de e-mail não configurado' in aviso['rotulo_situacao']
