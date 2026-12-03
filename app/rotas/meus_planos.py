import logging

import os

from flask import Blueprint, render_template, request, send_file

from ..avaliacao import pipeline
from ..paginas import coordenacao, meus_planos
from ..servicos import assinatura, assinatura_api, revisao
from ..servicos.planos import NaoEncontrado, Ocupado, Proibido, Protegido, Recusado, versao_protegida
from .comum import email, json_, nome_exibido as nome_usuario, ocupado, servicos, texto
from ..limites import ENVIO

# "Meus planos": cada professor vê as disciplinas em que a coordenação o vinculou como docente e entrega
# o plano de cada uma (a entrega oficial, que vai para a mesma pasta do NDE), acompanha a avaliação e pode
# atualizá-lo (mesmo assinado: a versão anterior vai para o histórico) ou excluí-lo. Sem disciplina vinculada,
# não há onde enviar plano.
log = logging.getLogger(__name__)
bp = Blueprint('meus_planos', __name__, url_prefix='/meus-planos')


def _dono():
    return email() or 'local'  # sem login (uso local), todos os envios ficam com o mesmo dono


@bp.get('')
def pagina():
    cfg = servicos().cfg
    nivel = assinatura_api.pode_assinar(cfg, servicos().usuarios.nivel_govbr(email())) if email() else 'ok'
    s = servicos()
    # Sem disciplina vinculada, a página explica os passos; quem é do NDE/NDB vê o aviso do sorteio e os planos
    # que esperam o parecer dele
    ctx = meus_planos.contexto(email(), cfg.pdf_max_mb, cfg.assinatura_api_ativa,
                               homologacao=cfg.assinatura_ambiente == 'homologacao', nivel=nivel)
    ctx['tem_disciplinas'] = bool(s.disciplinas.do_professor(_dono()))
    # Conta gov.br: o nível é conferido desde o primeiro acesso (só com a assinatura pelo gov.br de verdade)
    verificavel = cfg.govbr_ativo and cfg.assinatura_api_ativa and cfg.assinatura_ambiente != 'simulada'
    ctx['govbr_situacao'] = nivel if verificavel and email() else ''
    ctx['govbr_nivel'] = s.usuarios.nivel_govbr(email()) if ctx['govbr_situacao'] == 'ok' else ''
    ctx['govbr_vinculada'] = bool(email()) and s.usuarios.tem_govbr(email())
    ctx['govbr_tentou'] = request.args.get('govbr') == 'conferido'
    ctx['colegiados'] = s.colegiado.colegiados_de(email()) if email() else []
    ctx.update(_avaliacoes(s, request.args.get('periodo', ''), ctx['destaques']))
    # Abas: "Meus planos" (como docente) e "Avaliar planos" (como membro do NDE/NDB), para quem é do núcleo docente
    # ou já avaliou algum plano. Sem disciplina como docente, abre direto nas avaliações.
    ctx['mostrar_abas'] = bool(ctx['colegiados'] or ctx['pendentes'] or ctx['periodos_avaliados'])
    aba = request.args.get('aba', '')
    if not ctx['mostrar_abas']:
        aba = 'meus'
    elif aba not in ('meus', 'avaliar'):
        aba = 'meus' if ctx['tem_disciplinas'] else 'avaliar'
    ctx['aba'] = aba
    ctx['validar_meus'] = ctx['tem_disciplinas'] and aba == 'meus'  # sem disciplina, não há o que validar
    return render_template('meus_planos.html', **ctx)


def _avaliacoes(s, periodo, destaques):
    """Aba "Avaliar planos": os planos que esperam o parecer da pessoa (sempre) e os que ela avaliou, só do período
    escolhido (por padrão, o atual; 'todos' mostra todos), para não poluir a tela."""
    planos = s.colegiado.avaliacoes(email()) if email() else []
    for p in planos:  # assinado pelo docente: o ciclo acabou, o parecer não muda mais
        p['assinado'] = bool(s.assinaturas.vigente(p['arquivo']))
    pendentes = [p for p in planos if p['pendente']]
    avaliados = [p for p in planos if not p['pendente']]
    periodos = []
    for p in sorted(avaliados, key=lambda p: p['ordem']):
        if (p['periodo'], p['titulo_periodo']) not in periodos:
            periodos.append((p['periodo'], p['titulo_periodo']))
    validos = [v for v, _ in periodos]
    if periodo not in validos and periodo != 'todos':
        periodo = next((v for v in validos if destaques.get(v) == 'Atual'), validos[0] if validos else '')
    return {'pendentes': pendentes, 'periodos_avaliados': periodos, 'periodo_avaliados': periodo,
            'avaliados': avaliados if periodo == 'todos' else [p for p in avaliados if p['periodo'] == periodo]}


@bp.get('/lista')
def listar():
    s = servicos()
    planos = s.planos.do_professor(_dono())
    vigentes = s.revisao.vigentes()
    nomes = [p['nome'] for p in planos]
    versoes = s.planos.versoes.de_varios(nomes) if s.planos.versoes else {}
    ultimos = s.planos.versoes.ultimos_numeros(nomes) if s.planos.versoes else {}
    # Prazo de envio de cada período (o planejamento do curso guarda a data limite que a coordenação informou)
    siglas = {o['id']: o['curso'] for o in s.disciplinas.ofertas.listar(docente=_dono())}
    prazos = {(p['curso'], p['periodo']): p.get('prazo') for p in s.disciplinas.ofertas.planejamentos()}
    for plano in planos:  # parecer da coordenação/NDE/NDB, que vale sobre a avaliação da IA
        plano['revisao'] = revisao.resumo(vigentes.get(plano['nome']))
        # Aprovado na revisão: o professor assina pelo gov.br e envia o PDF assinado
        plano['assinatura'] = assinatura.resumo(s.assinaturas.vigente(plano['nome']))
        plano['pode_assinar'] = s.assinaturas.liberado(plano['nome'], _dono())
        # Versões anteriores (a atual é a seguinte à última arquivada, mesmo que ela tenha sido excluída)
        plano['versoes'] = versoes.get(plano['nome'], [])
        for v in plano['versoes']:  # aprovada e assinada: fica guardada
            v['protegida'] = versao_protegida(v)
        plano['versao'] = ultimos.get(plano['nome'], 0) + 1 if plano['tem_plano'] else None
        plano['prazo'] = prazos.get((siglas.get(plano['oferta_id']), plano['periodo'])) or ''
        # Etapa no fluxo (a mesma da Visão da coordenação), para a linha do tempo da disciplina
        plano['fluxo'] = coordenacao.etapa(
            True, plano['tem_plano'], plano['situacao'] in ('na_fila', 'validando', 'aguardando'),
            {} if plano['situacao'] == 'avaliado' else None, plano['revisao'], plano['assinatura'])
    return json_({'planos': planos})


@bp.post('/validar')
@ENVIO
def validar():
    """Põe na fila de avaliação da IA os planos do professor que ainda não têm revisão humana (coordenação,
    NDE ou NDB) sobre o PDF atual. Os revisados e os assinados ficam de fora: a avaliação da IA já não muda nada."""
    s = servicos()
    vigentes = s.revisao.vigentes()
    enviados = [p['nome'] for p in s.planos.do_professor(_dono()) if p['tem_plano']]
    alvos = [nome for nome in enviados if nome not in vigentes and not s.assinaturas.vigente(nome)]
    if not alvos:
        mensagem = ('Nenhum plano aguardando avaliação: os seus planos enviados já foram revisados pela coordenação, '
                    'pelo NDE ou pelo NDB.' if enviados else 'Você ainda não enviou nenhum plano para validar.')
        return json_({'status': 'sem_planos', 'mensagem': mensagem}, 422)
    for nome in alvos:  # um por vez, na mesma fila do painel; um plano já na fila não entra de novo
        s.validador.enfileirar(nome)
    return json_({'status': 'iniciado', 'planos': len(alvos)})


@bp.get('/versao')
def baixar_versao():
    """PDF de uma versão anterior do plano (?arquivo=, ?numero=; ?assinado=1 para o assinado)."""
    s = servicos()
    nome = request.args.get('arquivo', '')
    try:
        numero = int(request.args.get('numero', ''))
    except ValueError:
        return texto('Versão inválida.', 400)
    versao = s.planos.versoes.obter(nome, numero) if pipeline.nome_valido(nome) and s.planos.versoes else None
    assinado = request.args.get('assinado') == '1'
    if not versao or (assinado and not versao['tem_assinado']):
        return texto('Versão não encontrada.', 404)
    caminho = s.planos.versoes.caminho(nome, numero, assinado)
    if not os.path.isfile(caminho):
        return texto('Versão não encontrada.', 404)
    sufixo = '-assinado' if assinado else ''
    return send_file(caminho, mimetype='application/pdf',
                     download_name=f"{os.path.splitext(nome)[0]}-v{numero}{sufixo}.pdf")


@bp.post('')
@ENVIO
def enviar():
    """PDF do plano de uma disciplina (campo `oferta`) em que quem envia é docente."""
    arquivo = request.files.get('arquivo')
    if arquivo is None:
        return json_({'erro': 'Nenhum arquivo enviado'}, 400)
    try:
        oferta_id = int(request.form.get('oferta', ''))
    except ValueError:
        return json_({'erro': 'Escolha a disciplina do plano'}, 400)
    s = servicos()
    oferta = s.disciplinas.oferta(oferta_id)
    # Nomes dos docentes da disciplina, para conferir com o docente escrito no PDF (só gera aviso)
    nomes = [d['nome'] for d in s.disciplinas.nomes(oferta['docentes'])] if oferta else []
    if nome_usuario() and _dono() in (oferta or {}).get('docentes', []):
        nomes.append(nome_usuario())  # o nome da conta, mesmo antes de o cadastro guardá-lo
    nomes = list(dict.fromkeys(n for n in nomes if n))
    try:
        salvo = s.planos.enviar_para_oferta(oferta_id, arquivo, _dono(), nomes)
    except Recusado as erro:
        return json_({'erro': str(erro)}, 400)
    return json_(salvo)


@bp.delete('')
def excluir():
    nome = request.args.get('arquivo', '')
    if not pipeline.nome_valido(nome):
        return json_({'erro': 'Arquivo inválido'}, 400)
    try:
        servicos().planos.excluir_do_professor(nome, _dono())
    except Proibido:
        return json_({'erro': 'Você só pode excluir os planos das suas disciplinas'}, 403)
    except Protegido:
        return json_({'erro': 'O plano assinado não pode ser excluído; para corrigi-lo, use Enviar nova versão (a versão '
                              'assinada fica no histórico)'}, 403)
    except Ocupado:
        return ocupado()
    return json_({'excluido': nome})


@bp.delete('/versao')
def excluir_versao():
    """Exclui uma versão anterior do plano (?arquivo=, ?numero=), menos a aprovada e assinada."""
    nome = request.args.get('arquivo', '')
    try:
        numero = int(request.args.get('numero', ''))
    except ValueError:
        return json_({'erro': 'Versão inválida'}, 400)
    if not pipeline.nome_valido(nome):
        return json_({'erro': 'Arquivo inválido'}, 400)
    try:
        servicos().planos.excluir_versao(nome, numero, _dono())
    except Proibido:
        return json_({'erro': 'Você só pode excluir as versões dos planos das suas disciplinas'}, 403)
    except NaoEncontrado:
        return json_({'erro': 'Versão não encontrada'}, 404)
    except Protegido:
        return json_({'erro': 'A versão aprovada e assinada fica guardada e não pode ser excluída'}, 403)
    return json_({'excluida': numero})


@bp.post('/assinatura')
@ENVIO
def enviar_assinado():
    """PDF do plano aprovado, assinado pelo professor no assinador do gov.br (ver servicos/assinatura.py)."""
    s = servicos()
    nome = request.form.get('arquivo', '')
    pdf = request.files.get('pdf')
    if not pipeline.nome_valido(nome) or pdf is None:
        return json_({'erro': 'Envie o PDF assinado do plano'}, 400)
    dados = pdf.stream.read(s.cfg.pdf_max_mb * 1024 * 1024 + 1)
    if len(dados) > s.cfg.pdf_max_mb * 1024 * 1024:
        return json_({'erro': f'Arquivo maior que {s.cfg.pdf_max_mb} MB'}, 400)
    if not dados.startswith(b'%PDF-'):
        return json_({'erro': 'O conteúdo não é um PDF'}, 400)
    usuario = _dono()
    try:
        registro = s.assinaturas.registrar(nome, usuario, nome_usuario(),
                                           dados)
    except assinatura.NaoLiberado:
        return json_({'erro': 'Só quem enviou o plano o assina, e só depois de aprovado na revisão da '
                              'coordenação, do NDE ou do NDB'}, 403)
    except assinatura.AssinaturaInvalida as erro:
        return json_({'erro': str(erro)}, 422)
    except Exception:  # falha inesperada: registra no log e responde com uma mensagem, não com a página de erro
        log.exception('Falha ao conferir o PDF assinado de %s', nome)
        return json_({'erro': 'Erro interno ao conferir a assinatura; tente de novo ou avise a administração'}, 500)
    return json_({'assinatura': assinatura.resumo(registro)})
