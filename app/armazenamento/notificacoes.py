import threading
from datetime import datetime

# Histórico de avisos por plano (tabela notificacoes): cada e-mail que o sistema enviou, ou deixaria de enviar,
# sobre uma disciplina (a oferta do período): a quem, de que tipo, com que assunto e o que aconteceu. A
# coordenação vê o histórico de cada plano em Situação dos planos ("o docente diz que não recebeu").

ESQUEMA = """
CREATE TABLE IF NOT EXISTS notificacoes (
    id SERIAL PRIMARY KEY,
    oferta_id INTEGER NOT NULL,
    curso TEXT NOT NULL DEFAULT '',
    tipo TEXT NOT NULL,
    destinatario TEXT NOT NULL DEFAULT '',
    assunto TEXT NOT NULL DEFAULT '',
    situacao TEXT NOT NULL,
    por TEXT NOT NULL DEFAULT '',
    enviado_em TEXT NOT NULL
)
"""
INDICE = 'CREATE INDEX IF NOT EXISTS notificacoes_oferta ON notificacoes (oferta_id)'

# Rótulos para a tela
TIPOS = {
    'publicacao': 'Disciplinas publicadas', 'lembrete': 'Lembrete de envio', 'revisor': 'Plano para revisar',
    'lembrete_revisor': 'Lembrete ao revisor', 'parecer': 'Parecer do revisor', 'sem_revisor': 'Plano sem revisor',
}
SITUACOES = {
    'enviado': 'Enviado', 'sem_smtp': 'Não enviado: servidor de e-mail não configurado',
    'desligado': 'Não enviado: desligado pela coordenação',
}


class Notificacoes:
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

    def registrar(self, oferta_ids, curso, tipo, destinatarios, assunto, situacao, por=''):
        """Um registro por disciplina e destinatário (sem destinatário, um só, com o campo vazio)."""
        agora = datetime.now().isoformat(timespec='seconds')
        linhas = [(o, curso, tipo, d, assunto[:300], situacao, por, agora)
                  for o in oferta_ids for d in (list(destinatarios) or [''])]
        if not linhas:
            return
        with self._trava, self._conexao() as con:
            for linha in linhas:
                con.execute('INSERT INTO notificacoes (oferta_id, curso, tipo, destinatario, assunto, situacao, por, '
                            'enviado_em) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)', linha)

    def de_ofertas(self, oferta_ids):
        """{oferta_id: [aviso, ...]}, o mais recente primeiro, com os rótulos de tipo e situação."""
        ids = list(oferta_ids)
        saida = {i: [] for i in ids}
        if not ids:
            return saida
        marcas = ','.join(['%s'] * len(ids))
        with self._conexao() as con:
            for l in con.execute(f'SELECT * FROM notificacoes WHERE oferta_id IN ({marcas}) ORDER BY id DESC', ids):
                aviso = dict(l)
                aviso['rotulo_tipo'] = TIPOS.get(aviso['tipo'], aviso['tipo'])
                aviso['rotulo_situacao'] = SITUACOES.get(aviso['situacao'], aviso['situacao'])
                saida[l['oferta_id']].append(aviso)
        return saida


def _resumo(texto):
    """O trecho do e-mail que vai para o aviso do sistema: o primeiro parágrafo depois da saudação."""
    partes = [p.strip() for p in (texto or '').split('\n\n') if p.strip()]
    if partes and partes[0].startswith('Olá'):
        partes = partes[1:]
    return ' '.join((partes[0] if partes else '').split())[:300]


def avisar(correio, notificacoes, caixa, oferta_ids, curso, tipo, para, assunto, texto, link='', email_ligado=True,
           por=''):
    """Um aviso do sistema a uma ou mais pessoas:
    - por e-mail, se a coordenação não desligou este tipo (email_ligado);
    - no histórico de avisos das disciplinas (o que aconteceu com o e-mail);
    - sempre, na caixa de avisos de cada pessoa (o sino do cabeçalho), mesmo sem e-mail."""
    destinos = [para] if isinstance(para, str) else list(para)
    if email_ligado:
        correio.enviar(destinos, assunto, texto)
        situacao = 'enviado' if correio.ativo else 'sem_smtp'
    else:
        situacao = 'desligado'
    if notificacoes:
        notificacoes.registrar(oferta_ids, curso, tipo, destinos, assunto, situacao, por)
    if caixa:
        caixa.criar(destinos, tipo, assunto.replace('[Planos de Ensino] ', ''), _resumo(texto), link)
