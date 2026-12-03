import logging
import os
import shutil

from ..armazenamento import assinaturas
from .planos import Ocupado

log = logging.getLogger(__name__)

# Administração → Backup → "Remover todos os planos enviados": apaga os planos de todas as disciplinas, mesmo
# avaliados, revisados e assinados, para recomeçar os testes sem perder o resto (usuários, papéis, cursos,
# disciplinas e docentes dos períodos, ementário, configuração dos e-mails). Antes, cria um backup com a origem
# "Antes de remover os planos", que restaura tudo.

# O que é de um plano enviado, na pasta de resultados (os backups e as importações de PPC ficam)
PASTAS = ('historico', 'versoes', 'detalhes')
ARQUIVOS = ('validacao_planos.csv', 'donos.json', 'assinaturas.json', 'ocultos.json')
# No banco: as versões anteriores, os pareceres, a revisão vigente e o revisor designado de cada plano
TABELAS = ('versoes_planos', 'pareceres', 'revisoes', 'designacoes')


class LimpezaPlanos:
    def __init__(self, cfg, banco, validador, backup):
        self.cfg = cfg
        self.banco = banco
        self.validador = validador
        self.backup = backup

    def contar(self):
        """Quantos PDFs há na pasta de planos."""
        try:
            return sum(1 for n in os.listdir(self.cfg.planos_dir) if n.lower().endswith('.pdf'))
        except OSError:
            return 0

    def remover_todos(self, email):
        """Backup e, na mesma trava do validador (nenhuma avaliação ou envio no meio), apaga tudo o que é de
        plano enviado. Devolve (planos removidos, nome do backup). Levanta Ocupado com uma avaliação rodando e
        BackupOcupado com um backup ou uma restauração em andamento."""
        with self.validador.trava:
            if self.validador.andamento.rodando:
                raise Ocupado
            feito = self.backup.criar('antes-limpeza', travado=True)
            n = self.contar()
            self._apagar()
        log.warning('Todos os planos removidos por %s (%d PDF(s)); backup %s', email, n, feito['nome'])
        return n, feito['nome']

    def _apagar(self):
        self.validador.limpar_fila()
        self._esvaziar(self.cfg.planos_dir)
        protegido = os.path.normcase(os.path.abspath(self.backup.dir))
        for nome in PASTAS:
            caminho = os.path.join(self.cfg.resultados_dir, nome)
            if os.path.normcase(os.path.abspath(caminho)) != protegido:
                shutil.rmtree(caminho, ignore_errors=True)
        for nome in ARQUIVOS:
            try:
                os.remove(os.path.join(self.cfg.resultados_dir, nome))
            except FileNotFoundError:
                pass
        shutil.rmtree(assinaturas.pasta(self.cfg.resultados_dir), ignore_errors=True)
        with self.banco.conexao() as con:
            for tabela in TABELAS:
                con.execute(f'DELETE FROM {tabela}')
            con.execute("UPDATE ofertas SET enviado_em = NULL, enviado_por = NULL, aviso = '' "
                        'WHERE enviado_em IS NOT NULL OR enviado_por IS NOT NULL')

    def _esvaziar(self, pasta):
        """Apaga o conteúdo da pasta de planos (menos a pasta de backups, se estiver dentro dela)."""
        protegido = os.path.normcase(os.path.abspath(self.backup.dir))
        try:
            nomes = os.listdir(pasta)
        except FileNotFoundError:
            return
        for nome in nomes:
            caminho = os.path.join(pasta, nome)
            if os.path.normcase(os.path.abspath(caminho)) == protegido:
                continue
            if os.path.isdir(caminho):
                shutil.rmtree(caminho, ignore_errors=True)
            else:
                os.remove(caminho)
