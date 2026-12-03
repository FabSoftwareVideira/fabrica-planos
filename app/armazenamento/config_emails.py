import threading
from datetime import datetime

# E-mails de cada curso (Coordenação → E-mails): a coordenação liga e desliga cada tipo de e-mail do sistema
# (tabela emails_curso; por padrão, todos ligados) e o registro dos lembretes enviados (tabela lembretes), que
# limita o lembrete a um por dia em cada período.

TIPOS = [
    ('publicacao', 'Disciplinas publicadas',
     'Aos docentes, quando a coordenação publica o período ou inclui um docente depois de publicado.'),
    ('lembrete', 'Lembrete de envio',
     'Aos docentes que ainda não enviaram o plano, quando a coordenação manda o lembrete (no máximo um por dia).'),
    ('revisor', 'Plano para revisar',
     'Ao membro do núcleo docente (NDE/NDB) sorteado ou escolhido, e a cada nova versão do plano.'),
    ('lembrete_revisor', 'Lembrete ao revisor',
     'Ao membro do núcleo docente, quando um plano espera o parecer dele há alguns dias (no máximo um lembrete a '
     'cada intervalo, por plano).'),
    ('parecer', 'Parecer do revisor',
     'Aos docentes, a cada parecer: aprovado (assinar com o gov.br) ou com ajustes (enviar nova versão).'),
    ('sem_revisor', 'Plano sem revisor',
     'À coordenação, quando um plano avaliado pela IA não tem membro do núcleo docente para revisá-lo.'),
]
CHAVES = [t for t, _, _ in TIPOS]

ESQUEMA = """
CREATE TABLE IF NOT EXISTS emails_curso (
    curso TEXT PRIMARY KEY,
    desligados TEXT NOT NULL DEFAULT '',
    alterado_em TEXT,
    alterado_por TEXT NOT NULL DEFAULT ''
)
"""
ESQUEMA_LEMBRETES = """
CREATE TABLE IF NOT EXISTS lembretes (
    id SERIAL PRIMARY KEY,
    curso TEXT NOT NULL,
    periodo TEXT NOT NULL,
    enviado_em TEXT NOT NULL,
    enviado_por TEXT NOT NULL DEFAULT '',
    destinatarios INTEGER NOT NULL DEFAULT 0
)
"""


def _agora():
    return datetime.now().isoformat(timespec='seconds')


class ConfigEmails:
    def __init__(self, banco):
        self.banco = banco
        self._trava = threading.Lock()
        self.preparar_esquema()

    def preparar_esquema(self):
        with self._conexao() as con:
            con.execute(ESQUEMA)
            con.execute(ESQUEMA_LEMBRETES)

    def _conexao(self):
        return self.banco.conexao()

    # Tipos ligados e desligados ------------------------------------------------------------------------------

    def obter(self, curso):
        """{'desligados': {tipos}, 'alterado_em', 'alterado_por'} do curso (sem registro: tudo ligado)."""
        with self._conexao() as con:
            linha = con.execute('SELECT * FROM emails_curso WHERE curso = %s', (curso,)).fetchone()
        if not linha:
            return {'desligados': set(), 'alterado_em': None, 'alterado_por': ''}
        return {'desligados': {t for t in linha['desligados'].split(',') if t}, 'alterado_em': linha['alterado_em'],
                'alterado_por': linha['alterado_por']}

    def ativo(self, curso, tipo):
        return tipo not in self.obter(curso)['desligados']

    def salvar(self, curso, ligados, por=''):
        """Guarda quais tipos ficam ligados (os demais, de CHAVES, ficam desligados)."""
        desligados = ','.join(t for t in CHAVES if t not in set(ligados))
        with self._trava, self._conexao() as con:
            con.execute('INSERT INTO emails_curso (curso, desligados, alterado_em, alterado_por) VALUES (%s, %s, %s, %s) '
                        'ON CONFLICT (curso) DO UPDATE SET desligados = EXCLUDED.desligados, '
                        'alterado_em = EXCLUDED.alterado_em, alterado_por = EXCLUDED.alterado_por',
                        (curso, desligados, _agora(), por))

    # Lembretes ------------------------------------------------------------------------------------------------

    def registrar_lembrete(self, curso, periodo, por, destinatarios):
        with self._trava, self._conexao() as con:
            con.execute('INSERT INTO lembretes (curso, periodo, enviado_em, enviado_por, destinatarios) '
                        'VALUES (%s, %s, %s, %s, %s)', (curso, periodo, _agora(), por, destinatarios))

    def ultimo_lembrete(self, curso, periodo):
        """O lembrete mais recente do curso e período ({'enviado_em', 'enviado_por', 'destinatarios'}), ou None."""
        with self._conexao() as con:
            linha = con.execute('SELECT * FROM lembretes WHERE curso = %s AND periodo = %s ORDER BY id DESC LIMIT 1',
                                (curso, periodo)).fetchone()
        return dict(linha) if linha else None

    def lembrete_hoje(self, curso, periodo):
        """O lembrete já enviado hoje no curso e período, ou None (só um por dia)."""
        ultimo = self.ultimo_lembrete(curso, periodo)
        if ultimo and ultimo['enviado_em'][:10] == datetime.now().date().isoformat():
            return ultimo
        return None
