import threading
from datetime import datetime, timedelta

# Central de notificações (o sino do cabeçalho): os avisos de cada pessoa dentro do sistema, na tabela
# avisos_usuario. Todo aviso que o sistema manda por e-mail também entra aqui, sempre, mesmo com aquele e-mail
# desligado pela coordenação ou sem servidor de e-mail (armazenamento/notificacoes.py: avisar).

ESQUEMA = """
CREATE TABLE IF NOT EXISTS avisos_usuario (
    id SERIAL PRIMARY KEY,
    email TEXT NOT NULL,
    tipo TEXT NOT NULL DEFAULT '',
    titulo TEXT NOT NULL,
    resumo TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    criado_em TEXT NOT NULL,
    lido_em TEXT
)
"""
INDICE = 'CREATE INDEX IF NOT EXISTS avisos_usuario_email ON avisos_usuario (email, lido_em)'


def _agora():
    return datetime.now().isoformat(timespec='seconds')


class CaixaAvisos:
    def __init__(self, banco):
        self.banco = banco
        self._trava = threading.Lock()
        self.preparar_esquema()

    def preparar_esquema(self):
        with self._conexao() as con:
            con.execute(ESQUEMA)
            con.execute(INDICE)

    def _conexao(self):
        return self.banco.conexao()

    def criar(self, emails, tipo, titulo, resumo='', link=''):
        """Um aviso para cada pessoa (e-mail)."""
        emails = sorted({e.strip().lower() for e in emails if e and e.strip()})
        if not emails:
            return
        agora = _agora()
        with self._trava, self._conexao() as con:
            for e in emails:
                con.execute('INSERT INTO avisos_usuario (email, tipo, titulo, resumo, link, criado_em) '
                            'VALUES (%s, %s, %s, %s, %s, %s)', (e, tipo, titulo[:200], resumo[:400], link[:500], agora))

    def da_pessoa(self, email, limite=50):
        """Os avisos da pessoa, os mais recentes primeiro."""
        with self._conexao() as con:
            return [dict(l) for l in con.execute(
                'SELECT * FROM avisos_usuario WHERE email = %s ORDER BY id DESC LIMIT %s', (email, limite))]

    def nao_lidos(self, email):
        with self._conexao() as con:
            return con.execute('SELECT count(*) AS n FROM avisos_usuario WHERE email = %s AND lido_em IS NULL',
                               (email,)).fetchone()['n']

    def obter(self, id_, email):
        """O aviso, se for da pessoa (ninguém abre o aviso de outra)."""
        with self._conexao() as con:
            linha = con.execute('SELECT * FROM avisos_usuario WHERE id = %s AND email = %s', (id_, email)).fetchone()
        return dict(linha) if linha else None

    def marcar_lido(self, id_, email):
        with self._trava, self._conexao() as con:
            con.execute('UPDATE avisos_usuario SET lido_em = %s WHERE id = %s AND email = %s AND lido_em IS NULL',
                        (_agora(), id_, email))

    def marcar_todos(self, email):
        with self._trava, self._conexao() as con:
            return con.execute('UPDATE avisos_usuario SET lido_em = %s WHERE email = %s AND lido_em IS NULL',
                               (_agora(), email)).rowcount

    def limpar(self, dias_lidos=180, dias_max=365, agora=None):
        """Apaga os avisos lidos há mais de `dias_lidos` dias (contados da leitura) e qualquer aviso, mesmo não lido,
        criado há mais de `dias_max` dias. Devolve quantos foram apagados."""
        agora = agora or datetime.now()
        limite_lidos = (agora - timedelta(days=dias_lidos)).isoformat(timespec='seconds')
        limite_max = (agora - timedelta(days=dias_max)).isoformat(timespec='seconds')
        with self._trava, self._conexao() as con:
            return con.execute('DELETE FROM avisos_usuario WHERE (lido_em IS NOT NULL AND lido_em < %s) OR criado_em < %s',
                               (limite_lidos, limite_max)).rowcount
