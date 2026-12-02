"""Envio de e-mails do fluxo de revisão (servicos/colegiado.py), por SMTP (config: smtp_*).

Cada destinatário recebe a sua cópia (ninguém vê o endereço dos outros). O envio roda numa thread, para não
segurar a página nem a avaliação; uma falha só vai para o log. Sem SMTP_HOST, nada é enviado: o aviso fica
no log, o que basta em desenvolvimento."""
import logging
import smtplib
import ssl
import threading
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

log = logging.getLogger(__name__)

AVISO = ('[E-mail automático do Sistema de Validação de Planos de Ensino do IFC Campus Videira. '
         'Não responda: as respostas não são lidas.]\n\n')
ASSINATURA = ('\n\n—\nEste e-mail foi gerado automaticamente pelo Sistema de Validação de Planos de Ensino '
              '(IFC Campus Videira).\nNão responda a esta mensagem. Em caso de dúvida, procure a coordenação do curso.')


def _em_thread(tarefa):
    threading.Thread(target=tarefa, daemon=True).start()


class Correio:
    def __init__(self, cfg, executar=_em_thread):
        self.cfg = cfg
        self._executar = executar

    @property
    def ativo(self):
        return bool(self.cfg.smtp_host)

    def link(self, caminho):
        """Endereço completo de uma página do sistema (URL_PUBLICA + caminho)."""
        return (self.cfg.url_publica or '') + caminho

    def enviar(self, para, assunto, texto):
        """Envia `texto` a cada endereço de `para` (um ou vários). Devolve quantas mensagens saíram para envio."""
        destinos = sorted({e.strip().lower() for e in ([para] if isinstance(para, str) else para) if e and e.strip()})
        if not destinos:
            return 0
        if not self.ativo:
            log.info('E-mail não enviado (SMTP_HOST vazio) para %s: %s', ', '.join(destinos), assunto)
            return 0
        mensagens = [self._montar(destino, assunto, texto) for destino in destinos]
        self._executar(lambda: self._entregar(mensagens))
        return len(mensagens)

    def _montar(self, destino, assunto, texto):
        msg = EmailMessage()
        msg['From'] = formataddr(('Planos de Ensino · IFC Videira', self.cfg.smtp_remetente or self.cfg.smtp_usuario))
        msg['To'] = destino
        msg['Subject'] = assunto
        msg['Message-ID'] = make_msgid(domain=(self.cfg.smtp_remetente or 'planos@local').split('@')[-1])
        msg['Auto-Submitted'] = 'auto-generated'  # RFC 3834: respostas automáticas (férias etc.) não voltam
        msg.set_content(AVISO + texto + ASSINATURA)
        return msg

    def _entregar(self, mensagens):
        cfg = self.cfg
        try:
            if cfg.smtp_seguranca == 'ssl':
                conexao = smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_porta, timeout=30,
                                           context=ssl.create_default_context())
            else:
                conexao = smtplib.SMTP(cfg.smtp_host, cfg.smtp_porta, timeout=30)
            with conexao:
                if cfg.smtp_seguranca == 'starttls':
                    conexao.starttls(context=ssl.create_default_context())
                if cfg.smtp_usuario:
                    conexao.login(cfg.smtp_usuario, cfg.smtp_senha)
                for msg in mensagens:
                    conexao.send_message(msg)
                    log.info('E-mail enviado para %s: %s', msg['To'], msg['Subject'])
        except (OSError, smtplib.SMTPException) as erro:
            log.warning('Falha ao enviar e-mail (%s): %s', ', '.join(m['To'] for m in mensagens), erro)
