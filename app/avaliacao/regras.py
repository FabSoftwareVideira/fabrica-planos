import re

from .ppc_comparar import COBERTURA_MINIMA
from .prompt import CAMPOS
from .secoes import indica_onde_consultar_horario

# Porte do nó "Parsear Validação": regras determinísticas aplicadas sobre a resposta da IA.


def _comparar_com_ppc(validacao, ppc, nb, tem_ementa):
    """Ementa e referências comparadas com as do PPC (avaliacao/ppc_comparar.py), no lugar da avaliação da IA
    para a ementa. A lista completa do PPC, com o que foi encontrado, aparece no relatório do plano."""
    ementa = ppc.get('comparacao_ementa') or {}
    if ppc.get('ementa') and tem_ementa:
        total, faltando = ementa.get('temas', 0), ementa.get('faltando', [])
        if ementa.get('cobertura', 0) >= COBERTURA_MINIMA:
            validacao['ementa'] = {'status': 'OK', 'obs': f'Ementa conforme o PPC ({total - len(faltando)} de '
                                                          f'{total} temas).'}
        else:
            lista = '; '.join(faltando[:3]) + ('...' if len(faltando) > 3 else '')
            validacao['ementa'] = {'status': 'INCOMPLETO',
                                   'obs': (f'A ementa difere da do PPC: faltam {len(faltando)} de {total} temas '
                                           f'({lista[:220]}). Use a ementa do PPC.')}
    elif ppc.get('ementa'):
        validacao['ementa'] = {'status': 'AUSENTE', 'obs': 'Ementa não preenchida: copie a ementa do PPC.'}

    refs = ppc.get('comparacao_referencias') or {}
    basicas_ppc = ppc.get('basicas') or []
    atual = validacao['referencias']
    if basicas_ppc and nb:
        achadas = len(refs.get('basicas_do_ppc_no_plano', []))
        esperado = min(nb, len(basicas_ppc))
        if achadas < esperado:
            atual['status'] = 'INCOMPLETO'
            atual['obs'] += (f' Só {achadas} das {nb} básicas do plano estão na bibliografia básica do PPC; '
                             'as básicas devem vir do PPC.')
        else:
            atual['obs'] += ' As básicas constam no PPC.'
    if ppc.get('complementares'):
        atual['obs'] += (f" {len(refs.get('complementares_do_ppc_no_plano', []))} de "
                         f"{len(ppc['complementares'])} complementares do PPC citadas.")


def aplicar_regras(validacao, dados):
    nb = dados.get('refBasicas', 0)
    nc = dados.get('refComplementares', 0)
    ok_ref = nb >= 3 and nc >= 5
    validacao['referencias'] = {
        'status': 'OK' if ok_ref else 'INCOMPLETO',
        'obs': (
            f'{nb} referências básicas e {nc} complementares.' if ok_ref
            else f'{nb} referências básicas (mín. 3) e {nc} complementares (mín. 5).'
        ),
    }

    if dados.get('temObjGeral'):
        validacao['objetivos_geral'] = {'status': 'OK', 'obs': 'Objetivo geral preenchido.'}
    if dados.get('temObjEspecificos'):
        validacao['objetivos_especificos'] = {'status': 'OK', 'obs': 'Objetivos especificos preenchidos.'}
    # Horário decidido só por regra. Vale informar dias e horários ou indicar onde consultá-los (Planus, quadro de
    # horários, PTD, site): muitos docentes fazem assim, e o estudante encontra o horário do mesmo jeito.
    texto_horario = ' '.join((dados.get('textoHorario') or '').split())
    if dados.get('temHorarioAtendimento'):
        validacao['horario_atendimento'] = {'status': 'OK', 'obs': 'Horário de atendimento informado.'}
    elif indica_onde_consultar_horario(texto_horario):
        validacao['horario_atendimento'] = {'status': 'OK',
                                            'obs': f'Indica onde consultar o horário de atendimento ("{texto_horario[:120]}").'}
    elif texto_horario:
        validacao['horario_atendimento'] = {
            'status': 'INCOMPLETO',
            'obs': ('Não informa os dias e horários de atendimento nem onde consultá-los (ex.: Planus, quadro de '
                    f'horários, PTD) ("{texto_horario[:120]}").'),
        }
    else:
        validacao['horario_atendimento'] = {'status': 'AUSENTE', 'obs': 'Horário de atendimento não preenchido.'}

    if dados.get('ppc'):
        _comparar_com_ppc(validacao, dados['ppc'], nb, dados.get('temEmenta', True))

    proc = validacao.get('procedimentos_avaliacao') or {}
    if proc.get('status') == 'INCOMPLETO' and re.search('interdisciplinar', proc.get('obs', ''), re.IGNORECASE):
        validacao['procedimentos_avaliacao'] = {'status': 'OK', 'obs': 'Instrumentos de avaliacao descritos.'}

    sts = [(validacao.get(campo) or {}).get('status') for campo in CAMPOS]
    if 'AUSENTE' in sts:
        validacao['status_geral'] = 'REPROVADO'
    elif 'INCOMPLETO' in sts:
        validacao['status_geral'] = 'PENDENTE'
    else:
        validacao['status_geral'] = 'OK'
    return validacao
