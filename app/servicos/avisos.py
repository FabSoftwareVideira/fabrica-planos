"""Avisos por e-mail aos docentes sobre o planejamento do período (servicos/correio.py: todos marcados como
automáticos):
- quando a coordenação publica as disciplinas do período (ou inclui um docente depois de publicado), cada docente
  recebe a lista das disciplinas dele e o caminho para enviar os planos;
- a coordenação pode lembrar quem ainda não enviou o plano, com uma mensagem padrão que ela ajusta (curso,
  período e data limite), numa janela da Visão da coordenação."""
import logging
import os
from datetime import date

from ..armazenamento import ppc
from ..armazenamento.notificacoes import avisar
from ..avaliacao.identificacao import titulo_periodo

log = logging.getLogger(__name__)

# Campos que a mensagem do lembrete pode usar (substituídos para cada docente)
CAMPOS_LEMBRETE = ('{nome}', '{disciplinas}', '{curso}', '{periodo}', '{prazo}', '{link}')


class Invalido(Exception):
    pass


class LembreteJaEnviado(Invalido):
    """Já houve um lembrete hoje neste curso e período (o limite é um por dia)."""


def data_br(valor):
    """'2026-12-20' -> '20/12/2026' ('' se vazia ou inválida)."""
    try:
        return date.fromisoformat(valor or '').strftime('%d/%m/%Y')
    except ValueError:
        return ''


class Avisos:
    def __init__(self, cfg, disciplinas, usuarios, correio, config_emails=None, notificacoes=None, caixa=None):
        self.caixa = caixa  # avisos dentro do sistema (o sino do cabeçalho)
        self.cfg = cfg
        self.notificacoes = notificacoes  # histórico de avisos de cada plano (para a coordenação)
        self.config_emails = config_emails  # tipos de e-mail ligados no curso e registro dos lembretes
        self.disciplinas = disciplinas
        self.usuarios = usuarios
        self.correio = correio

    # Apoio ------------------------------------------------------------------------------------------------

    def _nome(self, email):
        return (self.usuarios.obter(email) or {}).get('nome') or email

    def _titulo(self, curso, periodo):
        """('Ciência da Computação', '2º semestre de 2027')."""
        ano, _, semestre = periodo.partition('.')
        ident = {'ano': ano, 'semestre': int(semestre) if semestre else None,
                 'oferta': 'semestral' if semestre else 'anual'}
        return ppc.CURSOS.get(curso, curso), titulo_periodo(ident)

    @staticmethod
    def _disciplina(oferta):
        codigo = f" ({oferta['codigo']})" if oferta.get('codigo') else ''
        return f"{oferta['nome']}{codigo} · Turma {oferta['turma']}"

    def _tem_plano(self, oferta):
        return bool(oferta.get('arquivo')) and os.path.isfile(os.path.join(self.cfg.planos_dir, oferta['arquivo']))

    def _por_docente(self, ofertas):
        por = {}
        for o in ofertas:
            for e in o['docentes']:
                por.setdefault(e, []).append(o)
        return por

    def _email_ligado(self, curso, tipo):
        """A coordenação não desligou este tipo de e-mail; desligado, o aviso vai só para o sino do sistema."""
        if self.config_emails and not self.config_emails.ativo(curso, tipo):
            log.info('E-mail "%s" desligado pela coordenação de %s: só o aviso no sistema', tipo, curso)
            return False
        return True

    # Publicação ---------------------------------------------------------------------------------------------

    def publicacao(self, curso, periodo, somente=None):
        """Avisa os docentes das disciplinas publicadas. `somente`: {email: {ids de oferta}} para avisar só esses
        vínculos (docente incluído depois da publicação). Devolve quantos docentes foram avisados."""
        ofertas = self.disciplinas.ofertas.listar(curso=curso, periodo=periodo)
        por = self._por_docente(ofertas)
        if somente is not None:
            por = {e: [o for o in os_ if o['id'] in somente.get(e, ())] for e, os_ in por.items() if e in somente}
            por = {e: os_ for e, os_ in por.items() if os_}
        ligado = self._email_ligado(curso, 'publicacao')
        nome_curso, titulo = self._titulo(curso, periodo)
        p = self.disciplinas.ofertas.planejamento(curso, periodo) or {}
        prazo = f'\nPrazo para o envio dos planos: {data_br(p["prazo"])}.' if data_br(p.get('prazo')) else ''
        for email, dele in por.items():
            lista = '\n'.join('- ' + self._disciplina(o) for o in dele)
            texto = (f'Olá, {self._nome(email)}.\n\n'
                     f'A coordenação de {nome_curso} publicou as disciplinas de {titulo}, e você está vinculado(a) '
                     f'como docente de:\n{lista}\n{prazo}\n'
                     'Envie o PDF do plano de ensino de cada disciplina, gerado no SIGAA, em Meus planos: '
                     f'{self.correio.link("/meus-planos")}\n\n'
                     'Depois do envio, o plano passa pela avaliação automática e pela revisão de um membro do núcleo '
                     'docente do curso (NDE/NDB). Aprovado, você o assina com a sua conta gov.br.')
            avisar(self.correio, self.notificacoes, self.caixa, [o['id'] for o in dele], curso, 'publicacao', email,
                   f'[Planos de Ensino] Disciplinas de {titulo} · {nome_curso}', texto, '/meus-planos', ligado)
        log.info('Aviso de publicação de %s %s: %d docente(s)', curso, periodo, len(por))
        return len(por)

    # Lembrete ------------------------------------------------------------------------------------------------

    def sem_plano(self, curso, periodo):
        """{email: [ofertas]} dos docentes com disciplina sem plano enviado no período publicado."""
        if (curso, periodo) not in self.disciplinas.ofertas.publicados():
            return {}
        return self._por_docente([o for o in self.disciplinas.ofertas.listar(curso=curso, periodo=periodo)
                                  if not self._tem_plano(o)])

    def mensagem_padrao(self, curso, periodo, prazo=''):
        """(assunto, texto) do lembrete, com os campos {nome}, {disciplinas} e {prazo} (trocados por docente)."""
        nome_curso, titulo = self._titulo(curso, periodo)
        assunto = f'[Planos de Ensino] Lembrete: envie os planos de {titulo} · {nome_curso}'
        texto = ('Olá, {nome}.\n\n'
                 f'A coordenação de {nome_curso} lembra que os planos de ensino de {titulo} devem ser enviados '
                 'até {prazo}. Ainda falta o plano destas disciplinas:\n{disciplinas}\n\n'
                 'Gere o PDF do plano no SIGAA e envie-o em Meus planos: {link}\n\n'
                 'Depois do envio, o plano passa pela avaliação automática e pela revisão do núcleo docente do curso; '
                 'aprovado, você o assina com a sua conta gov.br.')
        return assunto, texto

    def lembrar(self, curso, periodo, assunto, texto, prazo, por=''):
        """Envia o lembrete a quem ainda não enviou o plano, trocando os campos da mensagem por docente, e guarda a
        data limite no planejamento. Devolve quantos docentes receberam."""
        ligado = self._email_ligado(curso, 'lembrete')  # desligado, o lembrete vai só para o sino do sistema
        if self.config_emails and self.config_emails.lembrete_hoje(curso, periodo):
            raise LembreteJaEnviado('Já foi enviado um lembrete hoje neste período.')
        assunto, texto = (assunto or '').strip()[:200], (texto or '').strip()[:5000]
        if not assunto or not texto:
            raise Invalido('Preencha o assunto e a mensagem.')
        if prazo and not data_br(prazo):
            raise Invalido('Data limite inválida.')
        if prazo:
            self.disciplinas.ofertas.alterar_planejamento(curso, periodo, prazo=prazo)
        nome_curso, titulo = self._titulo(curso, periodo)
        pendentes = self.sem_plano(curso, periodo)
        for email, dele in pendentes.items():
            valores = {'{nome}': self._nome(email), '{disciplinas}': '\n'.join('- ' + self._disciplina(o) for o in dele),
                       '{curso}': nome_curso, '{periodo}': titulo, '{prazo}': data_br(prazo) or 'o prazo combinado',
                       '{link}': self.correio.link('/meus-planos')}
            corpo, titulo_msg = texto, assunto
            for campo, valor in valores.items():
                corpo, titulo_msg = corpo.replace(campo, valor), titulo_msg.replace(campo, valor)
            avisar(self.correio, self.notificacoes, self.caixa, [o['id'] for o in dele], curso, 'lembrete', email,
                   titulo_msg, corpo, '/meus-planos', ligado, por)
        if self.config_emails:
            self.config_emails.registrar_lembrete(curso, periodo, por, len(pendentes))
        log.info('Lembrete de %s %s (%s): %d docente(s)', curso, periodo, por, len(pendentes))
        return len(pendentes)
