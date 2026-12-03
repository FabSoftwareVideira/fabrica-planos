"""Administração → Backup → Remover todos os planos enviados: apaga os planos e o que é deles (mesmo
assinados), depois de um backup que restaura tudo; o resto (usuários, disciplinas, ementário) fica."""
import zipfile
from pathlib import Path

from conftest import PDF_COM_TEXTO
from test_backup import ADMIN, SERVIDOR, _criar_app, _dados, _servicos


def _com_plano_completo(tmp_path):
    c, planos = _criar_app(tmp_path, exigir_login=True, admins=frozenset({'admin@ifc.edu.br'}))
    s, res = _dados(c, planos)
    [oferta] = s.disciplinas.ofertas.listar()
    arquivo = oferta['arquivo']
    s.disciplinas.ofertas.registrar_envio(arquivo, 'fulano@ifc.edu.br')
    (planos / arquivo).write_bytes(PDF_COM_TEXTO)
    (planos / 'parcial.pdf.enviando').write_bytes(b'x')
    s.colegiado.designacoes.salvar(arquivo, 'CC', 'nde@ifc.edu.br', 'sorteio')
    s.planos.versoes.arquivar(arquivo, str(planos / arquivo), enviado_por='fulano@ifc.edu.br')
    (res / 'importacao_ppc').mkdir()
    (res / 'importacao_ppc' / 'CC.json').write_text('{}', encoding='utf-8')
    return c, s, planos, res, oferta, arquivo


def test_remove_todos_os_planos_e_guarda_backup(tmp_path):
    c, s, planos, res, oferta, arquivo = _com_plano_completo(tmp_path)
    assert s.limpeza.contar() == 3
    html = c.get('/administracao/backup', headers=ADMIN).get_data(as_text=True)
    assert 'Remover todos os planos enviados' in html and '<strong>3</strong> PDF(s)' in html

    # Sem digitar REMOVER, nada sai
    r = c.post('/administracao/planos/remover-todos', headers=ADMIN, data={'confirmacao': 'sim'})
    assert 'aviso=sem_confirmacao' in r.headers['Location'] and s.limpeza.contar() == 3
    # Só a administração
    assert c.post('/administracao/planos/remover-todos', headers=SERVIDOR, data={'confirmacao': 'REMOVER'}).status_code == 302
    assert s.limpeza.contar() == 3

    r = c.post('/administracao/planos/remover-todos', headers=ADMIN, data={'confirmacao': 'remover'})
    assert r.status_code == 303 and 'aviso=planos_removidos' in r.headers['Location'] and 'n=3' in r.headers['Location']
    assert list(planos.iterdir()) == []
    for nome in ('historico', 'versoes', 'assinados', 'validacao_planos.csv', 'donos.json', 'assinaturas.json',
                 'ocultos.json'):
        assert not (res / nome).exists(), nome
    assert (res / 'liberacoes.json').exists() and (res / 'importacao_ppc' / 'CC.json').exists()
    assert s.revisao.revisoes.obter('a.pdf') is None
    assert s.colegiado.designacoes.obter(arquivo) is None
    assert s.planos.versoes.listar(arquivo) == []
    depois = s.disciplinas.ofertas.obter(oferta['id'])
    assert depois['enviado_em'] is None and depois['docentes'] == ['fulano@ifc.edu.br']  # a disciplina fica
    assert s.usuarios.obter('fulano@ifc.edu.br')['ativo'] == 1
    assert s.ementario.ementario.do_curso('CC')

    # O backup de antes guarda tudo, com as tabelas novas, e a tela continua abrindo
    [feito] = [b for b in s.backup.listar() if b['origem'] == 'antes-limpeza']
    assert feito['rotulo'] == 'Antes de remover os planos' and feito['planos'] == 3
    with zipfile.ZipFile(Path(s.backup.dir) / feito['nome']) as z:
        sql = z.read('banco.sql')
        assert b'designacoes' in sql and b'nde@ifc.edu.br' in sql and b'ementario_historico' in sql
    html = c.get('/administracao/backup?aviso=planos_removidos&n=3', headers=ADMIN).get_data(as_text=True)
    assert 'Planos removidos: 3 PDF(s)' in html and 'Antes de remover os planos' in html
    assert c.get('/dashboard', headers=ADMIN).status_code == 200

    # Restaurar o backup traz os planos de volta
    s.backup.restaurar(feito['nome'])
    assert (planos / arquivo).exists() and s.revisao.revisoes.obter('a.pdf')['status'] == 'aprovado'
    assert s.colegiado.designacoes.obter(arquivo)['revisor_email'] == 'nde@ifc.edu.br'


def test_nao_remove_com_validacao_em_andamento(tmp_path):
    c, s, planos, *_ = _com_plano_completo(tmp_path)
    s.validador.andamento.iniciar(1)
    r = c.post('/administracao/planos/remover-todos', headers=ADMIN, data={'confirmacao': 'REMOVER'})
    assert 'aviso=ocupado' in r.headers['Location'] and s.limpeza.contar() == 3
    assert not s.backup.listar()
