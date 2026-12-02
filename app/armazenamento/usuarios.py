import threading
from datetime import datetime, timedelta

# Usuários que já entraram no sistema, no PostgreSQL (tabelas usuarios e papeis_curso): e-mail, nome (lido no login),
# se está ativo, primeiro e último acesso, e os papéis em cursos (coordenação, NDE ou NDB), que dão
# direito a revisar os planos daquele curso. Quem é administrador continua vindo de ADMIN_EMAILS.

# Intervalo mínimo entre duas gravações do último acesso de um mesmo usuário (evita uma escrita por requisição)
INTERVALO_ACESSO = timedelta(minutes=5)

ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
    email TEXT PRIMARY KEY,
    nome TEXT NOT NULL DEFAULT '',
    ativo INTEGER NOT NULL DEFAULT 1,
    primeiro_acesso TEXT NOT NULL,
    ultimo_acesso TEXT NOT NULL
)
"""

# Papel de um usuário num curso (sigla das 2 primeiras letras do código do componente, ex.: CC)
ESQUEMA_PAPEIS = """
CREATE TABLE IF NOT EXISTS papeis_curso (
    email TEXT NOT NULL,
    curso TEXT NOT NULL,
    papel TEXT NOT NULL,
    PRIMARY KEY (email, curso, papel)
)
"""

# Conta gov.br vinculada ao usuário: quem tem e-mail pessoal no gov.br entra pelo CPF. Guarda só um HMAC
# do CPF (rotas/govbr.py: _chave_cpf), nunca o número; uma conta gov.br por usuário e vice-versa. `nivel`:
# o nível da conta (bronze, prata ou ouro) informado pelo gov.br no último login ou vínculo; assinar pela API
# exige prata ou ouro.
ESQUEMA_GOVBR = """
CREATE TABLE IF NOT EXISTS vinculos_govbr (
    chave_cpf TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    vinculado_em TEXT NOT NULL,
    nivel TEXT NOT NULL DEFAULT '',
    nivel_em TEXT NOT NULL DEFAULT ''
)
"""
# Tabela criada antes das colunas nivel e nivel_em (quando o gov.br informou o nível, no login)
MIGRACAO_GOVBR = ("ALTER TABLE vinculos_govbr ADD COLUMN IF NOT EXISTS nivel TEXT NOT NULL DEFAULT ''",
                  "ALTER TABLE vinculos_govbr ADD COLUMN IF NOT EXISTS nivel_em TEXT NOT NULL DEFAULT ''")

# Nome: `nome` é o que o sistema mostra; `nome_login`, o que a conta de login (Google ou gov.br) informa. Quem
# escolhe o próprio nome em Meu perfil (nome_proprio) não o tem sobrescrito pelo login.
MIGRACAO_NOME = ("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS nome_login TEXT NOT NULL DEFAULT ''",
                 "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS nome_proprio BOOLEAN NOT NULL DEFAULT FALSE")
NOME_MAX = 120

PAPEIS_CURSO = {'coordenador': 'Coordenação', 'nde': 'NDE', 'ndb': 'NDB'}

ORDENS = {
    'acesso': 'ultimo_acesso DESC, email',
    'nome': "CASE WHEN nome = '' THEN 1 ELSE 0 END, lower(nome), email",
    'email': 'email',
    'cadastro': 'primeiro_acesso DESC, email',
}


def _agora():
    return datetime.now().isoformat(timespec='seconds')


def _como_texto(texto):
    return ''.join(c for c in texto.lower() if c not in '%_')


class Usuarios:
    def __init__(self, banco):
        self.banco = banco
        self._trava = threading.Lock()
        self.preparar_esquema()

    def preparar_esquema(self):
        """Cria as tabelas que faltam e aplica as migrações (na partida e depois de restaurar um backup,
        que recria as tabelas como estavam quando ele foi feito)."""
        with self._conexao() as con:
            con.execute(ESQUEMA)
            con.execute(ESQUEMA_PAPEIS)
            con.execute(ESQUEMA_GOVBR)
            for comando in MIGRACAO_GOVBR + MIGRACAO_NOME:
                con.execute(comando)

    def _conexao(self):
        return self.banco.conexao()

    def registrar_acesso(self, email, nome=''):
        """Cadastra no primeiro acesso; depois atualiza o nome (quando vem um) e o último acesso, no máximo
        a cada INTERVALO_ACESSO. Devolve o usuário (dict)."""
        agora = datetime.now()
        with self._trava, self._conexao() as con:
            atual = con.execute('SELECT * FROM usuarios WHERE email = %s', (email,)).fetchone()
            if atual is None:
                con.execute('INSERT INTO usuarios (email, nome, nome_login, primeiro_acesso, ultimo_acesso) '
                            'VALUES (%s, %s, %s, %s, %s)',
                            (email, nome, nome, agora.isoformat(timespec='seconds'), agora.isoformat(timespec='seconds')))
                return dict(con.execute('SELECT * FROM usuarios WHERE email = %s', (email,)).fetchone())
            nome_login = nome or atual['nome_login']
            # O nome escolhido em Meu perfil fica; senão, vale o da conta de login
            nome_novo = atual['nome'] if atual['nome_proprio'] else (nome or atual['nome'])
            antigo = datetime.fromisoformat(atual['ultimo_acesso'])
            if (nome_novo != atual['nome'] or nome_login != atual['nome_login']
                    or agora - antigo >= INTERVALO_ACESSO):
                con.execute('UPDATE usuarios SET nome = %s, nome_login = %s, ultimo_acesso = %s WHERE email = %s',
                            (nome_novo, nome_login, agora.isoformat(timespec='seconds'), email))
                atual = con.execute('SELECT * FROM usuarios WHERE email = %s', (email,)).fetchone()
            return dict(atual)

    def definir_nome(self, email, nome):
        """Nome escolhido pelo usuário (Meu perfil). Vazio volta a usar o da conta de login. Devolve o nome
        que passa a valer."""
        nome = ' '.join((nome or '').split())[:NOME_MAX]
        with self._trava, self._conexao() as con:
            if nome:
                con.execute('UPDATE usuarios SET nome = %s, nome_proprio = TRUE WHERE email = %s', (nome, email))
            else:
                con.execute('UPDATE usuarios SET nome = nome_login, nome_proprio = FALSE WHERE email = %s', (email,))
            linha = con.execute('SELECT nome FROM usuarios WHERE email = %s', (email,)).fetchone()
        return linha['nome'] if linha else ''

    def obter(self, email):
        with self._conexao() as con:
            linha = con.execute('SELECT * FROM usuarios WHERE email = %s', (email,)).fetchone()
        return dict(linha) if linha else None

    # Vínculo com a conta gov.br --------------------------------------------------------------------

    def vincular_govbr(self, chave_cpf, email, nivel=''):
        """Liga a conta gov.br (pela chave do CPF) ao e-mail; desfaz o vínculo anterior de cada um."""
        with self._trava, self._conexao() as con:
            con.execute('DELETE FROM vinculos_govbr WHERE chave_cpf = %s OR email = %s', (chave_cpf, email))
            agora = _agora()
            con.execute('INSERT INTO vinculos_govbr (chave_cpf, email, vinculado_em, nivel, nivel_em) '
                        'VALUES (%s, %s, %s, %s, %s)', (chave_cpf, email, agora, nivel or '', agora if nivel else ''))

    def definir_nivel_govbr(self, chave_cpf, nivel):
        """Atualiza o nível da conta gov.br vinculada (a cada login com gov.br)."""
        with self._trava, self._conexao() as con:
            con.execute('UPDATE vinculos_govbr SET nivel = %s, nivel_em = %s WHERE chave_cpf = %s',
                        (nivel or '', _agora() if nivel else '', chave_cpf))

    def govbr_de(self, email):
        """{'vinculado_em', 'nivel', 'nivel_em'} da conta gov.br vinculada (sem o CPF), ou None."""
        with self._conexao() as con:
            linha = con.execute('SELECT vinculado_em, nivel, nivel_em FROM vinculos_govbr WHERE email = %s',
                                (email,)).fetchone()
        return dict(linha) if linha else None

    def nivel_govbr_conferido(self, email):
        """(nível, quando o gov.br o informou: ISO ou '') da conta gov.br vinculada ao usuário."""
        with self._conexao() as con:
            linha = con.execute('SELECT nivel, nivel_em FROM vinculos_govbr WHERE email = %s', (email,)).fetchone()
        return (linha['nivel'], linha['nivel_em']) if linha else ('', '')

    def nivel_govbr(self, email):
        """Nível da conta gov.br vinculada ao usuário ('bronze', 'prata', 'ouro'), ou '' se não se sabe."""
        with self._conexao() as con:
            linha = con.execute('SELECT nivel FROM vinculos_govbr WHERE email = %s', (email,)).fetchone()
        return linha['nivel'] if linha else ''

    def email_do_govbr(self, chave_cpf):
        with self._conexao() as con:
            linha = con.execute('SELECT email FROM vinculos_govbr WHERE chave_cpf = %s', (chave_cpf,)).fetchone()
        return linha['email'] if linha else None

    def tem_govbr(self, email):
        with self._conexao() as con:
            return con.execute('SELECT 1 FROM vinculos_govbr WHERE email = %s', (email,)).fetchone() is not None

    def desvincular_govbr(self, email):
        with self._trava, self._conexao() as con:
            return con.execute('DELETE FROM vinculos_govbr WHERE email = %s', (email,)).rowcount > 0

    def definir_ativo(self, email, ativo):
        """Ativa ou desativa; devolve False se o usuário não existir."""
        with self._trava, self._conexao() as con:
            return con.execute('UPDATE usuarios SET ativo = %s WHERE email = %s',
                               (1 if ativo else 0, email)).rowcount > 0

    def listar(self, busca='', situacao='', papel='', admins=(), ordem='acesso', pagina=1, por_pagina=20):
        """Página de usuários filtrada. situacao: 'ativos', 'inativos' ou '' (todos); papel: 'admin',
        'consulta' ou '' (todos), conforme a lista de administradores. Devolve (usuários, total)."""
        condicoes, valores = [], []
        if busca:
            condicoes.append("(lower(nome) LIKE %s OR lower(email) LIKE %s)")
            valores += ['%' + _como_texto(busca) + '%'] * 2
        if situacao in ('ativos', 'inativos'):
            condicoes.append('ativo = %s')
            valores.append(1 if situacao == 'ativos' else 0)
        if papel == 'revisor':
            condicoes.append('email IN (SELECT email FROM papeis_curso)')
        elif papel in ('admin', 'consulta'):
            marcas = ','.join(['%s'] * len(admins)) or "''"
            condicoes.append(f"email {'IN' if papel == 'admin' else 'NOT IN'} ({marcas})")
            valores += list(admins)
        onde = ('WHERE ' + ' AND '.join(condicoes)) if condicoes else ''
        with self._conexao() as con:
            total = con.execute(f'SELECT count(*) AS n FROM usuarios {onde}', valores).fetchone()['n']
            linhas = con.execute(f'SELECT * FROM usuarios {onde} ORDER BY {ORDENS.get(ordem, ORDENS["acesso"])} '
                                 'LIMIT %s OFFSET %s', valores + [por_pagina, (pagina - 1) * por_pagina]).fetchall()
        return [dict(l) for l in linhas], total

    # Papéis em cursos ------------------------------------------------------------------------------

    def papeis(self, email):
        """[(curso, papel)] do usuário, em ordem de curso."""
        with self._conexao() as con:
            linhas = con.execute('SELECT curso, papel FROM papeis_curso WHERE email = %s ORDER BY curso, papel',
                                 (email,)).fetchall()
        return [(l['curso'], l['papel']) for l in linhas]

    def papeis_de(self, emails):
        """{email: [(curso, papel)]} de vários usuários de uma vez (para a tabela da administração)."""
        emails = list(emails)
        if not emails:
            return {}
        marcas = ','.join(['%s'] * len(emails))
        with self._conexao() as con:
            linhas = con.execute(f'SELECT email, curso, papel FROM papeis_curso WHERE email IN ({marcas}) '
                                 'ORDER BY curso, papel', emails).fetchall()
        saida = {e: [] for e in emails}
        for l in linhas:
            saida[l['email']].append((l['curso'], l['papel']))
        return saida

    def adicionar_papel(self, email, curso, papel):
        """Dá ao usuário (já cadastrado) o papel no curso; devolve False se o usuário não existir."""
        with self._trava, self._conexao() as con:
            if con.execute('SELECT 1 FROM usuarios WHERE email = %s', (email,)).fetchone() is None:
                return False
            con.execute('INSERT INTO papeis_curso (email, curso, papel) VALUES (%s, %s, %s) '
                        'ON CONFLICT DO NOTHING', (email, curso, papel))
            return True

    def membros(self, curso, papeis=None):
        """[(email, papel)] de quem tem papel no curso (cadastrado ou não), opcionalmente só destes papéis."""
        with self._conexao() as con:
            linhas = con.execute('SELECT email, papel FROM papeis_curso WHERE curso = %s ORDER BY papel, email',
                                 (curso,)).fetchall()
        return [(l['email'], l['papel']) for l in linhas if papeis is None or l['papel'] in papeis]

    def sugestoes(self):
        """[{'email', 'nome'}] para escolher pessoas pelo nome ou e-mail (autocompletar): os usuários ativos e os
        docentes já vinculados a disciplinas, mesmo os que ainda não entraram no sistema (sem nome)."""
        with self._conexao() as con:
            docentes = con.execute("SELECT to_regclass('oferta_docentes') AS t").fetchone()['t']
            consulta = 'SELECT email, nome FROM usuarios WHERE ativo = 1'
            if docentes:
                consulta += (" UNION SELECT DISTINCT email, '' FROM oferta_docentes "
                             'WHERE email NOT IN (SELECT email FROM usuarios)')
            linhas = con.execute(f'SELECT email, nome FROM ({consulta}) AS p ORDER BY nome = \'\', lower(nome), email')
            return [{'email': l['email'], 'nome': l['nome']} for l in linhas]

    def adicionar_membro(self, email, curso, papel):
        """Dá o papel no curso pelo e-mail, mesmo a quem ainda não entrou no sistema (a coordenação monta o
        NDE/NDB antes do primeiro acesso dos membros). Devolve False se já tinha o papel."""
        with self._trava, self._conexao() as con:
            return con.execute('INSERT INTO papeis_curso (email, curso, papel) VALUES (%s, %s, %s) '
                               'ON CONFLICT DO NOTHING', (email, curso, papel)).rowcount > 0

    def remover_papel(self, email, curso, papel):
        with self._trava, self._conexao() as con:
            return con.execute('DELETE FROM papeis_curso WHERE email = %s AND curso = %s AND papel = %s',
                               (email, curso, papel)).rowcount > 0

    def cursos_com_papel(self):
        """Siglas dos cursos que já têm alguém com papel (para a lista de cursos da administração)."""
        with self._conexao() as con:
            return [l['curso'] for l in con.execute('SELECT DISTINCT curso FROM papeis_curso ORDER BY curso')]

    def contar(self):
        with self._conexao() as con:
            linha = con.execute('SELECT count(*) AS total, coalesce(sum(ativo), 0)::int AS ativos '
                                'FROM usuarios').fetchone()
        total, ativos = linha['total'], linha['ativos']
        return {'total': total, 'ativos': ativos, 'inativos': total - ativos}
