import threading
from datetime import datetime

# Histórico de pareceres (tabela pareceres): cada parecer dado sobre um plano, em ordem, com a versão do plano
# a que se refere. A tabela revisoes guarda só o parecer vigente (e o perde quando o docente envia uma nova
# versão); aqui fica tudo, para o revisor acompanhar o plano até a aprovação (Meus planos → Avaliar planos).

ESQUEMA = """
CREATE TABLE IF NOT EXISTS pareceres (
    id SERIAL PRIMARY KEY,
    arquivo TEXT NOT NULL,
    versao INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL,
    status_ia TEXT NOT NULL DEFAULT '',
    comentario TEXT NOT NULL DEFAULT '',
    revisor_email TEXT NOT NULL,
    revisor_nome TEXT NOT NULL DEFAULT '',
    papel TEXT NOT NULL DEFAULT '',
    revisado_em TEXT NOT NULL
)
"""
INDICE = 'CREATE INDEX IF NOT EXISTS pareceres_arquivo ON pareceres (arquivo)'


class Pareceres:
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

    def registrar(self, arquivo, versao, revisao):
        """Acrescenta ao histórico o parecer `revisao` (o dict gravado em revisoes) sobre a versão `versao`."""
        with self._trava, self._conexao() as con:
            con.execute('INSERT INTO pareceres (arquivo, versao, status, status_ia, comentario, revisor_email, '
                        'revisor_nome, papel, revisado_em) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)',
                        (arquivo, versao, revisao['status'], revisao.get('status_ia', ''),
                         revisao.get('comentario', ''), revisao['revisor_email'], revisao.get('revisor_nome', ''),
                         revisao.get('papel', ''), revisao.get('revisado_em') or datetime.now().isoformat(timespec='seconds')))

    def arquivos_do_revisor(self, email):
        """Planos em que a pessoa já deu algum parecer."""
        with self._conexao() as con:
            return [l['arquivo'] for l in con.execute(
                'SELECT DISTINCT arquivo FROM pareceres WHERE revisor_email = %s', (email,))]

    def de_varios(self, arquivos):
        """{arquivo: [parecer, ...]} em ordem (o mais antigo primeiro)."""
        arquivos = list(arquivos)
        saida = {a: [] for a in arquivos}
        if not arquivos:
            return saida
        marcas = ','.join(['%s'] * len(arquivos))
        with self._conexao() as con:
            for l in con.execute(f'SELECT * FROM pareceres WHERE arquivo IN ({marcas}) ORDER BY id', arquivos):
                saida[l['arquivo']].append(dict(l))
        return saida
