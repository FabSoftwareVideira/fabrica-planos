"""Colegiado que revisa os planos de cada curso (NDE na graduação, NDB nos integrados; ver ppc.NIVEIS) e o
fluxo de revisão por e-mail.

- A coordenação monta o colegiado pelo e-mail de cada membro, mesmo de quem ainda não entrou no sistema, e
  pode mudá-lo a qualquer momento.
- Quando a IA termina de avaliar um plano enviado pelo professor (pipeline -> Validador.ao_avaliar), um
  membro é sorteado para revisá-lo (entre os que têm menos planos pendentes, fora os docentes da disciplina)
  e recebe um e-mail. Numa versão nova do plano, o mesmo revisor é avisado de novo.
- A cada parecer, os docentes recebem um e-mail: aprovado (pode assinar) ou com ajustes (enviar nova versão).
- A coordenação vê o revisor de cada plano e pode trocá-lo; o novo revisor é avisado.
Enquanto o plano tem revisor designado, só ele e a coordenação dão o parecer (servicos/revisao.py)."""
import logging
import os
import random
import re
import threading
import time
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import quote

from ..armazenamento import ppc
from ..armazenamento.notificacoes import avisar
from ..armazenamento.usuarios import PAPEIS_CURSO
from ..avaliacao.identificacao import _ordem_periodo as ordem_periodo, titulo_periodo
from .revisao import STATUS_REVISAO, resumo as resumo_revisao

log = logging.getLogger(__name__)

STATUS_IA = {'OK': 'aprovado', 'PENDENTE': 'com pendências', 'REPROVADO': 'reprovado'}


class Invalido(Exception):
    pass


class Colegiado:
    def __init__(self, cfg, usuarios, disciplinas, revisao, designacoes, correio, sortear=random.choice, pareceres=None,
                 config_emails=None, notificacoes=None, caixa=None):
        self.cfg = cfg
        self.usuarios = usuarios
        self.disciplinas = disciplinas
        self.revisao = revisao
        self.designacoes = designacoes
        self.correio = correio
        self._sortear = sortear
        self.pareceres = pareceres
        self.config_emails = config_emails  # tipos de e-mail que a coordenação desligou no curso
        self.notificacoes = notificacoes  # histórico de avisos de cada plano (para a coordenação)
        self.caixa = caixa  # avisos dentro do sistema (o sino do cabeçalho)

    # Membros ------------------------------------------------------------------------------------------

    def papeis(self, curso):
        """Papéis do colegiado do curso: ('nde',) na graduação, ('ndb',) nos integrados, os dois se o curso
        não tem nível definido."""
        colegiado = ppc.colegiado(curso)
        return (colegiado,) if colegiado else ('nde', 'ndb')

    def membros(self, curso):
        """[{'email', 'nome', 'cadastrado', 'papel', 'rotulo', 'pendentes'}] do colegiado do curso."""
        lista = self.usuarios.membros(curso, self.papeis(curso))
        nomes = {n['email']: n for n in self.disciplinas.nomes([e for e, _ in lista])}
        carga = self._carga(curso)
        return [{'email': e, 'nome': nomes.get(e, {}).get('nome') or e, 'cadastrado': nomes.get(e, {}).get('cadastrado'),
                 'papel': p, 'rotulo': PAPEIS_CURSO.get(p, p), 'pendentes': carga.get(e, 0)} for e, p in lista]

    def eh_membro(self, curso, email):
        return any(e == email for e, _ in self.usuarios.membros(curso, self.papeis(curso)))

    def adicionar_membro(self, curso, email, papel=None):
        email = (email or '').strip().lower()
        if not re.fullmatch(r'[^@\s]+@' + re.escape(self.cfg.email_dominio), email):
            raise Invalido(f'Use o e-mail institucional (@{self.cfg.email_dominio}).')
        papel = papel or self.papeis(curso)[0]
        if papel not in self.papeis(curso):
            raise Invalido('Papel inválido para este curso: na graduação é o NDE; nos integrados, o NDB.')
        return self.usuarios.adicionar_membro(email, curso, papel)

    def remover_membro(self, curso, email, papel, por=''):
        """Tira o membro. Os planos que ele ainda não começou a avaliar vão para outro membro, sorteado; os que ele já
        começou (deu algum parecer) continuam com ele até a aprovação, a não ser que a coordenação troque."""
        if not self.usuarios.remover_papel(email, curso, papel):
            return False
        if not self.eh_membro(curso, email):
            for arquivo, d in self.designacoes.todas(curso).items():
                if d['revisor_email'] == email and self.pendente(arquivo) and not self.iniciou(arquivo, email):
                    self._redesignar(arquivo, por)
        return True

    def iniciou(self, arquivo, email):
        """A pessoa já deu algum parecer sobre o plano (começou a avaliá-lo)."""
        return bool(self.pareceres) and any(h['revisor_email'] == email
                                            for h in self.pareceres.de_varios([arquivo])[arquivo])

    def colegiados_de(self, email):
        """[{'curso', 'nome_curso', 'papel'}] dos colegiados (NDE/NDB) de que a pessoa faz parte."""
        cursos = self.disciplinas.cursos()
        return [{'curso': c, 'nome_curso': cursos.get(c, c), 'papel': PAPEIS_CURSO.get(p, p)}
                for c, p in self.usuarios.papeis(email) if p in ('nde', 'ndb') and p in self.papeis(c)]

    def avaliacoes(self, email):
        """Planos da aba "Avaliar planos" de Meus planos: os designados para a pessoa e os que ela já avaliou (mesmo
        se a coordenação trocou o revisor depois). Cada um: {'arquivo', 'disciplina', 'curso', 'periodo',
        'titulo_periodo', 'ordem', 'designado' (é o revisor atual), 'pendente' (espera o parecer dela),
        'nova_versao' (o docente reenviou depois de um parecer), 'revisao' (parecer vigente), 'historico'
        ([{versao, status, parecer, comentario, revisor, revisado_em, meu}], o mais recente primeiro)}.
        Os pendentes vêm primeiro; depois, do período mais recente para o mais antigo."""
        designados = self.designacoes.do_revisor(email)
        arquivos = list(designados) + [a for a in (self.pareceres.arquivos_do_revisor(email) if self.pareceres else [])
                                       if a not in designados]
        historicos = self.pareceres.de_varios(arquivos) if self.pareceres else {}
        planos = []
        for arquivo in arquivos:
            oferta = self.disciplinas.do_arquivo(arquivo)
            if not oferta:
                continue
            ident = self.disciplinas.identificacao(oferta)
            disciplina, curso = self._descricao(oferta)
            d = designados.get(arquivo)
            vigente = self.revisao.vigente(arquivo)
            historico = [{'versao': h['versao'], 'status': h['status'], 'parecer': STATUS_REVISAO.get(h['status'], h['status']),
                          'comentario': h['comentario'], 'revisor': h['revisor_nome'] or h['revisor_email'],
                          'papel': h['papel'], 'revisado_em': h['revisado_em'], 'meu': h['revisor_email'] == email}
                         for h in reversed(historicos.get(arquivo, []))]
            pendente = d is not None and self.pendente(arquivo)
            if not pendente and not vigente and not historico:
                continue  # designado, mas o docente excluiu o PDF antes de qualquer parecer: nada a mostrar
            planos.append({
                'arquivo': arquivo, 'disciplina': disciplina, 'curso': curso, 'periodo': ident['periodo'],
                'titulo_periodo': titulo_periodo(ident), 'ordem': ordem_periodo(ident), 'designado': d is not None,
                'designado_em': d['designado_em'] if d else '', 'pendente': pendente,
                'nova_versao': d is not None and vigente is None and ((d.get('avisos') or 0) > 1 or bool(historico)),
                'revisao': resumo_revisao(vigente), 'historico': historico,
            })
        planos.sort(key=lambda p: (not p['pendente'], p['ordem'], p['disciplina']))
        return planos

    # Designação ---------------------------------------------------------------------------------------

    def designacao(self, arquivo):
        return self.designacoes.obter(arquivo)

    def revisor_designado(self, arquivo):
        """E-mail do revisor designado para o plano, ou None."""
        d = self.designacoes.obter(arquivo)
        return d['revisor_email'] if d else None

    def pendente(self, arquivo):
        """O plano tem PDF na pasta (o docente não o excluiu) e ele ainda não tem parecer."""
        return os.path.isfile(os.path.join(self.cfg.planos_dir, arquivo)) and self.revisao.vigente(arquivo) is None

    def candidatos(self, arquivo, curso):
        """E-mails do colegiado que podem revisar o plano (os docentes da disciplina ficam de fora)."""
        docentes = set(self.disciplinas.docentes_do_arquivo(arquivo))
        return sorted({e for e, _ in self.usuarios.membros(curso, self.papeis(curso))} - docentes)

    def _carga(self, curso):
        """{revisor: planos designados ainda sem parecer} no curso."""
        return Counter(d['revisor_email'] for a, d in self.designacoes.todas(curso).items() if self.pendente(a))

    def sortear(self, arquivo, curso):
        candidatos = self.candidatos(arquivo, curso)
        if not candidatos:
            return None
        carga = self._carga(curso)
        menor = min(carga.get(c, 0) for c in candidatos)
        return self._sortear([c for c in candidatos if carga.get(c, 0) == menor])

    def plano_avaliado(self, arquivo, status_ia=''):
        """Chamado quando a IA termina de avaliar um plano. Designa (por sorteio) o revisor, se ainda não há um
        válido, e o avisa da versão atual do plano; não repete o aviso da mesma versão (a validação diária
        avalia de novo todos os planos)."""
        oferta = self.disciplinas.do_arquivo(arquivo)
        if not oferta or not self.pendente(arquivo):
            return None
        curso, versao = oferta['curso'], self.revisao.assinatura(arquivo)
        d = self.designacoes.obter(arquivo)
        if d and d['assinatura'] == versao and d['avisado_em']:
            return d
        # O revisor fica com o plano se ainda pode revisar ou se já começou a avaliá-lo: o mesmo avaliador vai até a
        # aprovação (só a coordenação troca)
        if d and (d['revisor_email'] in self.candidatos(arquivo, curso) or self.iniciou(arquivo, d['revisor_email'])):
            nova_versao = bool(d['avisado_em'])
        else:
            revisor = self.sortear(arquivo, curso)
            if not revisor:
                self._avisar_sem_membros(oferta, arquivo)
                return None
            d = self.designacoes.salvar(arquivo, curso, revisor, 'sorteio')
            nova_versao = False
        self._avisar_revisor(d, oferta, status_ia, nova_versao)
        self.designacoes.marcar_aviso(arquivo, versao)
        return self.designacoes.obter(arquivo)

    def designar(self, arquivo, email, por):
        """A coordenação escolhe o revisor do plano; ele é avisado se o plano ainda espera parecer."""
        oferta = self.disciplinas.do_arquivo(arquivo)
        if not oferta:
            raise Invalido('Plano sem disciplina: não há núcleo docente para revisá-lo.')
        email = (email or '').strip().lower()
        if email not in self.candidatos(arquivo, oferta['curso']):
            raise Invalido('Escolha um membro do núcleo docente do curso que não seja docente da disciplina.')
        d = self.designacoes.obter(arquivo)
        if d and d['revisor_email'] == email:
            return d
        d = self.designacoes.salvar(arquivo, oferta['curso'], email, por)
        if self.pendente(arquivo):
            self._avisar_revisor(d, oferta, '', False)
            self.designacoes.marcar_aviso(arquivo, self.revisao.assinatura(arquivo))
        log.info('Revisor de %s: %s (designado por %s)', arquivo, email, por)
        return self.designacoes.obter(arquivo)

    def _redesignar(self, arquivo, por):
        oferta = self.disciplinas.do_arquivo(arquivo)
        if not oferta:
            return
        revisor = self.sortear(arquivo, oferta['curso'])
        if not revisor:
            self.designacoes.remover(arquivo)
            self._avisar_sem_membros(oferta, arquivo)
            return
        d = self.designacoes.salvar(arquivo, oferta['curso'], revisor, 'sorteio')
        self._avisar_revisor(d, oferta, '', False)
        self.designacoes.marcar_aviso(arquivo, self.revisao.assinatura(arquivo))

    # E-mails ------------------------------------------------------------------------------------------

    def _descricao(self, oferta):
        ident = self.disciplinas.identificacao(oferta)
        codigo = f" ({ident['codigo']})" if ident.get('codigo') else ''
        return ident['disciplina'] + codigo, f"{ident['curso']} · {ident['periodo']}"

    def _nucleo(self, curso):
        """'NDE' (graduação), 'NDB' (integrados) ou 'NDE/NDB' (curso sem nível definido)."""
        return '/'.join(PAPEIS_CURSO[p] for p in self.papeis(curso))

    def _nome(self, email):
        u = self.usuarios.obter(email)
        return (u or {}).get('nome') or email

    def _email_ligado(self, curso, tipo):
        """A coordenação do curso não desligou este tipo de e-mail (Coordenação → E-mails). Desligado, o aviso
        continua indo para o sino do sistema e fica no histórico como não enviado."""
        if self.config_emails and not self.config_emails.ativo(curso, tipo):
            log.info('E-mail "%s" desligado pela coordenação de %s: só o aviso no sistema', tipo, curso)
            return False
        return True

    def _enviar(self, oferta, tipo, para, assunto, texto, link):
        avisar(self.correio, self.notificacoes, self.caixa, [oferta['id']], oferta['curso'], tipo, para, assunto, texto,
               link, self._email_ligado(oferta['curso'], tipo))

    def _avisar_revisor(self, d, oferta, status_ia, nova_versao):
        disciplina, curso = self._descricao(oferta)
        docentes = ', '.join(n['nome'] for n in self.disciplinas.nomes(oferta['docentes'])) or '—'
        nucleo = self._nucleo(oferta['curso'])
        quem = 'pela coordenação do curso' if d['designado_por'] != 'sorteio' else 'por sorteio'
        if nova_versao:
            assunto = f'[Planos de Ensino] Nova versão para revisar: {disciplina}'
            abertura = (f'O docente enviou uma nova versão do plano de ensino de {disciplina} ({curso}), que '
                        'você está revisando.')
        else:
            assunto = f'[Planos de Ensino] Plano para revisar: {disciplina}'
            abertura = (f'Como membro do núcleo docente do curso ({nucleo}), você foi designado(a) {quem} para '
                        f'revisar o plano de ensino de {disciplina} ({curso}).')
        ia = f'\nAvaliação automática (IA): {STATUS_IA.get(status_ia, status_ia)}.' if status_ia else ''
        caminho = '/relatorio?arquivo=' + quote(d['arquivo']) + '&modo=revisao#revisao'
        texto = (f'Olá, {self._nome(d["revisor_email"])}.\n\n{abertura}\n\nDocente(s): {docentes}{ia}\n\n'
                 'Confira a avaliação da IA, o PDF e registre o seu parecer (aprovado, ajustes necessários ou '
                 'reprovado). O docente só assina o plano com o gov.br depois da sua aprovação.\n\n'
                 f'Acesse: {self.correio.link(caminho)}')
        self._enviar(oferta, 'revisor', d['revisor_email'], assunto, texto, caminho)

    def _avisar_sem_membros(self, oferta, arquivo):
        coordenacao = [e for e, _ in self.usuarios.membros(oferta['curso'], ('coordenador',))]
        disciplina, curso = self._descricao(oferta)
        nucleo = self._nucleo(oferta['curso'])
        log.warning('Nenhum membro do núcleo docente disponível para revisar %s (%s)', arquivo, oferta['curso'])
        self._enviar(oferta, 'sem_revisor', coordenacao, f'[Planos de Ensino] Plano sem revisor: {disciplina}', (
            f'O plano de ensino de {disciplina} ({curso}) foi avaliado pela IA, mas não há membro do núcleo docente '
            f'do curso ({nucleo}) disponível para revisá-lo: não há membros cadastrados, ou todos são docentes da '
            'disciplina.\n\n'
            f'Cadastre os membros do {nucleo} ou escolha um revisor em: {self.correio.link("/coordenacao/colegiado")}'),
            f'/coordenacao/colegiado?curso={oferta["curso"]}')

    def parecer_registrado(self, arquivo, revisao, versao=1):
        """Guarda o parecer no histórico do plano (versão `versao`) e avisa os docentes: aprovado (assinar com o
        gov.br) ou ajustes (enviar nova versão)."""
        if self.pareceres:
            self.pareceres.registrar(arquivo, versao, revisao)
        oferta = self.disciplinas.do_arquivo(arquivo)
        if not oferta or not oferta['docentes']:
            return
        disciplina, curso = self._descricao(oferta)
        revisor = revisao.get('revisor_nome') or revisao.get('revisor_email')
        comentario = f'\n\nComentário do revisor:\n{revisao["comentario"]}' if revisao.get('comentario') else ''
        link = self.correio.link('/meus-planos')
        if revisao['status'] == 'OK':
            assunto = f'[Planos de Ensino] Plano aprovado: {disciplina}'
            corpo = (f'O plano de ensino de {disciplina} ({curso}) foi aprovado por {revisor} '
                     f'({revisao.get("papel")}).{comentario}\n\nAgora é só assiná-lo com a sua conta gov.br em '
                     f'Meus planos: {link}')
        else:
            parecer = 'precisa de ajustes' if revisao['status'] == 'PENDENTE' else 'foi reprovado'
            assunto = f'[Planos de Ensino] Plano com ajustes: {disciplina}'
            corpo = (f'O plano de ensino de {disciplina} ({curso}) {parecer}, segundo {revisor} '
                     f'({revisao.get("papel")}).{comentario}\n\nCorrija o plano no SIGAA, gere o PDF de novo e '
                     f'envie-o em Meus planos, pelo botão "Enviar nova versão": {link}\n'
                     'A nova versão passa pela avaliação automática e volta para o mesmo revisor.')
        for email in oferta['docentes']:
            self._enviar(oferta, 'parecer', email, assunto, f'Olá, {self._nome(email)}.\n\n{corpo}', '/meus-planos')

    # Lembrete automático ao revisor ------------------------------------------------------------------------

    def lembrar_revisores(self, agora=None):
        """Lembra cada revisor (no sistema e, se a coordenação não desligou, por e-mail) dos planos que esperam o
        parecer dele há `revisor_lembrete_dias` dias ou mais, contados do último aviso (ou do último lembrete).
        Devolve quantos lembretes foram dados."""
        agora = agora or datetime.now()
        intervalo = timedelta(days=self.cfg.revisor_lembrete_dias)
        lembrados = 0
        for arquivo, d in self.designacoes.todas().items():
            desde = d.get('lembrado_em') or d.get('avisado_em')
            if not desde or not self.pendente(arquivo):
                continue
            try:
                if agora - datetime.fromisoformat(desde) < intervalo:
                    continue
            except ValueError:
                continue
            oferta = self.disciplinas.do_arquivo(arquivo)
            if not oferta:
                continue
            disciplina, curso = self._descricao(oferta)
            dias = (agora - datetime.fromisoformat(d['avisado_em'])).days if d.get('avisado_em') else 0
            caminho = '/relatorio?arquivo=' + quote(arquivo) + '&modo=revisao#revisao'
            texto = (f'Olá, {self._nome(d["revisor_email"])}.\n\n'
                     f'O plano de ensino de {disciplina} ({curso}) espera o seu parecer há {dias} dia'
                     f'{"s" if dias != 1 else ""}. O docente só pode assinar o plano depois da sua aprovação.\n\n'
                     'Confira a avaliação da IA e o PDF lado a lado e registre o parecer: '
                     f'{self.correio.link(caminho)}\n\n'
                     'Se não puder revisar este plano, avise a coordenação do curso para que ela escolha outro membro.')
            self._enviar(oferta, 'lembrete_revisor', d['revisor_email'],
                         f'[Planos de Ensino] Lembrete: plano aguardando o seu parecer: {disciplina}', texto, caminho)
            lembrados += 1
            self.designacoes.marcar_lembrete(arquivo, agora.isoformat(timespec='seconds'))
        if lembrados:
            log.info('Lembrete aos revisores: %d plano(s) aguardando o parecer', lembrados)
        return lembrados

    def limpar_avisos(self, agora=None):
        """Limpeza diária da caixa de avisos (o sino): os lidos há mais de AVISOS_LIDOS_DIAS e qualquer um com mais
        de AVISOS_MAX_DIAS. O histórico de avisos por plano (coordenação) não entra: é o registro do que foi enviado."""
        if not self.caixa:
            return 0
        apagados = self.caixa.limpar(self.cfg.avisos_lidos_dias, self.cfg.avisos_max_dias, agora)
        if apagados:
            log.info('Caixa de avisos: %d aviso(s) antigo(s) apagado(s)', apagados)
        return apagados

    def iniciar_agendador(self, hora=8):
        """Uma vez por dia, na hora dada, lembra os revisores dos planos parados e limpa a caixa de avisos antiga
        (thread em segundo plano)."""
        def rodar():
            while True:
                agora = datetime.now()
                alvo = agora.replace(hour=hora, minute=0, second=0, microsecond=0)
                if alvo <= agora:
                    alvo += timedelta(days=1)
                time.sleep(max(1, (alvo - agora).total_seconds()))
                try:
                    self.lembrar_revisores()
                except Exception:
                    log.exception('Falha no lembrete automático aos revisores')
                try:
                    self.limpar_avisos()
                except Exception:
                    log.exception('Falha na limpeza da caixa de avisos')
        threading.Thread(target=rodar, daemon=True).start()

