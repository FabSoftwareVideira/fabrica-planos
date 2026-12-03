import json
import os
import threading
from datetime import datetime

# Ementário do PPC de cada curso (tabela ementario): a ementa e a bibliografia de cada disciplina, com que a
# avaliação compara os planos (avaliacao/ppc_comparar.py). Na primeira vez, cada curso recebe o ementário de
# armazenamento/ementarios/<CURSO>.json (extraído do PPC vigente); depois, quem o mantém é a coordenação do curso
# (Coordenação → Ementário do PPC), editando cada disciplina ou importando o PDF de um PPC novo. Toda mudança fica
# no histórico (ementario_historico), com o que havia antes.

PASTA_INICIAL = os.path.join(os.path.dirname(__file__), 'ementarios')

ESQUEMA = """
CREATE TABLE IF NOT EXISTS ementario (
    curso TEXT NOT NULL,
    chave TEXT NOT NULL,
    codigo TEXT NOT NULL DEFAULT '',
    ementa TEXT NOT NULL DEFAULT '',
    basicas TEXT NOT NULL DEFAULT '[]',
    complementares TEXT NOT NULL DEFAULT '[]',
    atualizado_em TEXT NOT NULL,
    atualizado_por TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (curso, chave)
)
"""
ESQUEMA_HISTORICO = """
CREATE TABLE IF NOT EXISTS ementario_historico (
    id SERIAL PRIMARY KEY,
    curso TEXT NOT NULL,
    chave TEXT NOT NULL DEFAULT '',
    acao TEXT NOT NULL,
    por TEXT NOT NULL DEFAULT '',
    em TEXT NOT NULL,
    antes TEXT
)
"""

ACOES = {
    'carga': 'Ementário inicial carregado do PPC vigente', 'incluida': 'Disciplina incluída',
    'editada': 'Disciplina alterada', 'removida': 'Disciplina removida', 'importada': 'Atualizada pela importação do PPC',
    'importada_nova': 'Incluída pela importação do PPC', 'importada_removida': 'Removida na importação do PPC',
}


def _agora():
    return datetime.now().isoformat(timespec='seconds')


def _dados(linha):
    return {'codigo': linha['codigo'], 'ementa': linha['ementa'], 'basicas': json.loads(linha['basicas']),
            'complementares': json.loads(linha['complementares']), 'atualizado_em': linha['atualizado_em'],
            'atualizado_por': linha['atualizado_por']}


def iniciais():
    """{curso: {chave: dados}} dos arquivos da carga inicial."""
    saida = {}
    if os.path.isdir(PASTA_INICIAL):
        for nome in sorted(os.listdir(PASTA_INICIAL)):
            if nome.endswith('.json'):
                with open(os.path.join(PASTA_INICIAL, nome), encoding='utf-8') as arq:
                    saida[nome[:-5]] = json.load(arq)
    return saida


class Ementario:
    def __init__(self, banco):
        self.banco = banco
        self._trava = threading.Lock()
        self.preparar_esquema()

    def _conexao(self):
        return self.banco.conexao()

    def preparar_esquema(self):
        """Cria as tabelas e dá a cada curso o ementário inicial, só na primeira vez (o histórico registra a
        carga: um curso cujo ementário a coordenação esvaziou não o recebe de novo)."""
        with self._trava, self._conexao() as con:
            con.execute(ESQUEMA)
            con.execute(ESQUEMA_HISTORICO)
            for curso, disciplinas in iniciais().items():
                if con.execute("SELECT 1 FROM ementario_historico WHERE curso = %s AND acao = 'carga' LIMIT 1",
                               (curso,)).fetchone() or \
                        con.execute('SELECT 1 FROM ementario WHERE curso = %s LIMIT 1', (curso,)).fetchone():
                    continue
                agora = _agora()
                for chave, d in disciplinas.items():
                    self._gravar(con, curso, chave, d, 'PPC vigente', agora)
                con.execute("INSERT INTO ementario_historico (curso, acao, por, em) VALUES (%s, 'carga', %s, %s)",
                            (curso, 'sistema', agora))

    @staticmethod
    def _gravar(con, curso, chave, d, por, agora):
        con.execute('INSERT INTO ementario (curso, chave, codigo, ementa, basicas, complementares, atualizado_em, '
                    'atualizado_por) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (curso, chave) DO UPDATE SET '
                    'codigo = EXCLUDED.codigo, ementa = EXCLUDED.ementa, basicas = EXCLUDED.basicas, '
                    'complementares = EXCLUDED.complementares, atualizado_em = EXCLUDED.atualizado_em, '
                    'atualizado_por = EXCLUDED.atualizado_por',
                    (curso, chave, d.get('codigo') or '', d.get('ementa') or '',
                     json.dumps(list(d.get('basicas') or []), ensure_ascii=False),
                     json.dumps(list(d.get('complementares') or []), ensure_ascii=False), agora, por))

    @staticmethod
    def _registrar(con, curso, chave, acao, por, antes, agora):
        con.execute('INSERT INTO ementario_historico (curso, chave, acao, por, em, antes) VALUES (%s, %s, %s, %s, %s, %s)',
                    (curso, chave, acao, por, agora,
                     json.dumps({k: antes[k] for k in ('codigo', 'ementa', 'basicas', 'complementares')},
                                ensure_ascii=False) if antes else None))

    def do_curso(self, curso):
        """{chave (nome da disciplina): {'codigo', 'ementa', 'basicas', 'complementares', ...}}."""
        with self._conexao() as con:
            return {l['chave']: _dados(l) for l in con.execute(
                'SELECT * FROM ementario WHERE curso = %s ORDER BY chave', (curso,))}

    def obter(self, curso, chave):
        with self._conexao() as con:
            linha = con.execute('SELECT * FROM ementario WHERE curso = %s AND chave = %s', (curso, chave)).fetchone()
        return _dados(linha) if linha else None

    def salvar(self, curso, chave, dados, por, chave_antiga=None):
        """Inclui ou altera a disciplina (renomeia, se `chave_antiga` for outra), guardando o que havia antes."""
        agora = _agora()
        with self._trava, self._conexao() as con:
            antiga = chave_antiga or chave
            linha = con.execute('SELECT * FROM ementario WHERE curso = %s AND chave = %s', (curso, antiga)).fetchone()
            antes = _dados(linha) if linha else None
            if antes and antiga != chave:
                con.execute('DELETE FROM ementario WHERE curso = %s AND chave = %s', (curso, antiga))
            self._gravar(con, curso, chave, dados, por, agora)
            self._registrar(con, curso, chave, 'editada' if antes else 'incluida', por, antes, agora)

    def remover(self, curso, chave, por):
        agora = _agora()
        with self._trava, self._conexao() as con:
            linha = con.execute('SELECT * FROM ementario WHERE curso = %s AND chave = %s', (curso, chave)).fetchone()
            if not linha:
                return False
            con.execute('DELETE FROM ementario WHERE curso = %s AND chave = %s', (curso, chave))
            self._registrar(con, curso, chave, 'removida', por, _dados(linha), agora)
            return True

    def importar(self, curso, gravar, remover, por):
        """Aplica uma importação de PPC de uma vez: `gravar` {chave: dados} (novas e alteradas) e `remover`
        [chave]. Devolve quantas disciplinas mudaram."""
        agora = _agora()
        n = 0
        with self._trava, self._conexao() as con:
            for chave, d in gravar.items():
                linha = con.execute('SELECT * FROM ementario WHERE curso = %s AND chave = %s', (curso, chave)).fetchone()
                self._gravar(con, curso, chave, d, por, agora)
                self._registrar(con, curso, chave, 'importada' if linha else 'importada_nova', por,
                                _dados(linha) if linha else None, agora)
                n += 1
            for chave in remover:
                linha = con.execute('SELECT * FROM ementario WHERE curso = %s AND chave = %s', (curso, chave)).fetchone()
                if linha:
                    con.execute('DELETE FROM ementario WHERE curso = %s AND chave = %s', (curso, chave))
                    self._registrar(con, curso, chave, 'importada_removida', por, _dados(linha), agora)
                    n += 1
        return n

    def historico(self, curso, chave=None, limite=50):
        """As mudanças do ementário do curso (ou de uma disciplina), as mais recentes primeiro."""
        sql, args = 'SELECT * FROM ementario_historico WHERE curso = %s', [curso]
        if chave is not None:
            sql += ' AND chave = %s'
            args.append(chave)
        with self._conexao() as con:
            linhas = [dict(l) for l in con.execute(sql + ' ORDER BY id DESC LIMIT %s', args + [limite])]
        for l in linhas:
            l['rotulo'] = ACOES.get(l['acao'], l['acao'])
            l['antes'] = json.loads(l['antes']) if l['antes'] else None
        return linhas
