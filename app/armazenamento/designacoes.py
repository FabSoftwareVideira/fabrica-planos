import threading
from datetime import datetime

# Revisor designado para cada plano (tabela designacoes): o membro do NDE ou do NDB sorteado quando a IA
# termina de avaliar o plano, ou o que a coordenação escolheu. `assinatura` é a versão do PDF (tamanho e
# data, como nas revisões) sobre a qual o revisor foi avisado por e-mail: uma versão nova gera novo aviso.

ESQUEMA = """
CREATE TABLE IF NOT EXISTS designacoes (
    arquivo TEXT PRIMARY KEY,
    curso TEXT NOT NULL DEFAULT '',
    revisor_email TEXT NOT NULL,
    designado_em TEXT NOT NULL,
    designado_por TEXT NOT NULL DEFAULT '',
    assinatura TEXT NOT NULL DEFAULT '',
    avisado_em TEXT
)
"""


def _agora():
    return datetime.now().isoformat(timespec='seconds')


class Designacoes:
    def __init__(self, banco):
        self.banco = banco
        self._trava = threading.Lock()
        self.preparar_esquema()

    def preparar_esquema(self):
        with self._conexao() as con:
            con.execute(ESQUEMA)
            # Quantas versões do plano o revisor já recebeu por e-mail (mais de uma: o docente reenviou)
            con.execute('ALTER TABLE designacoes ADD COLUMN IF NOT EXISTS avisos INTEGER NOT NULL DEFAULT 0')
            # Último lembrete automático ao revisor (plano esperando o parecer há dias)
            con.execute('ALTER TABLE designacoes ADD COLUMN IF NOT EXISTS lembrado_em TEXT')

    def _conexao(self):
        return self.banco.conexao()

    def obter(self, arquivo):
        with self._conexao() as con:
            linha = con.execute('SELECT * FROM designacoes WHERE arquivo = %s', (arquivo,)).fetchone()
        return dict(linha) if linha else None

    def todas(self, curso=None):
        """{arquivo: designação}, de um curso ou de todos."""
        with self._conexao() as con:
            if curso:
                linhas = con.execute('SELECT * FROM designacoes WHERE curso = %s', (curso,))
            else:
                linhas = con.execute('SELECT * FROM designacoes')
            return {l['arquivo']: dict(l) for l in linhas}

    def do_revisor(self, email):
        """{arquivo: designação} dos planos designados para este revisor."""
        with self._conexao() as con:
            return {l['arquivo']: dict(l) for l in con.execute(
                'SELECT * FROM designacoes WHERE revisor_email = %s ORDER BY designado_em', (email,))}

    def salvar(self, arquivo, curso, revisor_email, designado_por):
        """Designa (ou troca) o revisor do plano. A versão avisada fica vazia até o e-mail sair."""
        with self._trava, self._conexao() as con:
            con.execute('INSERT INTO designacoes (arquivo, curso, revisor_email, designado_em, designado_por) '
                        'VALUES (%s, %s, %s, %s, %s) ON CONFLICT (arquivo) DO UPDATE SET curso = EXCLUDED.curso, '
                        'revisor_email = EXCLUDED.revisor_email, designado_em = EXCLUDED.designado_em, '
                        "designado_por = EXCLUDED.designado_por, assinatura = '', avisado_em = NULL, avisos = 0, lembrado_em = NULL",
                        (arquivo, curso, revisor_email, _agora(), designado_por))
        return self.obter(arquivo)

    def marcar_aviso(self, arquivo, assinatura):
        """O revisor foi avisado da versão `assinatura` do plano."""
        with self._trava, self._conexao() as con:
            con.execute('UPDATE designacoes SET assinatura = %s, avisado_em = %s, avisos = avisos + 1, lembrado_em = NULL '
                        'WHERE arquivo = %s',
                        (assinatura, _agora(), arquivo))

    def marcar_lembrete(self, arquivo, quando):
        with self._trava, self._conexao() as con:
            con.execute('UPDATE designacoes SET lembrado_em = %s WHERE arquivo = %s', (quando, arquivo))

    def remover(self, arquivo):
        with self._trava, self._conexao() as con:
            con.execute('DELETE FROM designacoes WHERE arquivo = %s', (arquivo,))
