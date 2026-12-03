from flask import Blueprint, redirect, render_template, request

from .comum import email, mesma_origem, servicos, texto

# Central de notificações: os avisos de cada pessoa dentro do sistema (armazenamento/caixa_avisos.py). O sino do
# cabeçalho mostra os mais recentes; aqui ficam todos. Abrir um aviso o marca como lido e leva à página dele.
bp = Blueprint('avisos', __name__)


def _destino_seguro(link):
    """Só caminhos deste site (o link é gravado pelo próprio sistema, mas por garantia)."""
    return link if link and link.startswith('/') and not link.startswith('//') else '/meus-planos'


@bp.get('/avisos')
def lista():
    usuario = email()
    if not usuario:
        return redirect('/meus-planos')
    return render_template('avisos.html', avisos=servicos().caixa.da_pessoa(usuario, limite=200))


@bp.get('/avisos/<int:id_>')
def abrir(id_):
    usuario = email()
    aviso = servicos().caixa.obter(id_, usuario) if usuario else None
    if not aviso:
        return texto('Aviso não encontrado.', 404)
    servicos().caixa.marcar_lido(id_, usuario)
    return redirect(_destino_seguro(aviso['link']))


@bp.post('/avisos/lidos')
def marcar_todos():
    usuario = email()
    if not usuario or not mesma_origem():
        return texto('Requisição recusada', 403)
    servicos().caixa.marcar_todos(usuario)
    volta = request.form.get('rd', '')
    return redirect(_destino_seguro(volta) if volta else '/avisos', 303)
