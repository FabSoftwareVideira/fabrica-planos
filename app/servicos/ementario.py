import json
import logging
import os
import re
import threading
from datetime import datetime, timedelta

from ..avaliacao import ementario_ppc, ppc_comparar

log = logging.getLogger(__name__)

# Ementário do PPC mantido pela coordenação (Coordenação → Ementário do PPC; armazenamento/ementario.py):
# - editar uma disciplina (ementa e bibliografia, uma referência por linha);
# - importar o PDF de um PPC novo: o extrator (avaliacao/ementario_ppc.py) roda em segundo plano (uns 45 s), e a
#   coordenação vê o que muda (disciplinas novas, alteradas e que saíram) antes de aplicar o que escolher;
# - revalidar os planos do período, para que a avaliação use o ementário novo.
# As avaliações já feitas guardam o PPC com que foram comparadas: mudar o ementário só vale para as próximas.

CAMPOS = ('codigo', 'ementa', 'basicas', 'complementares')
ROTULOS_CAMPOS = {'codigo': 'código', 'ementa': 'ementa', 'basicas': 'bibliografia básica',
                  'complementares': 'bibliografia complementar'}


class Invalido(ValueError):
    pass


def _em_thread(tarefa):
    threading.Thread(target=tarefa, daemon=True).start()


def referencias(texto):
    """Uma referência por linha (linhas vazias e numeração "1." ou "[1]" no início são ignoradas)."""
    return [re.sub(r'^\s*(\[\d{1,2}\]|\d{1,2}\s*[.)-])\s*', '', l).strip()
            for l in (texto or '').splitlines() if l.strip()]


def _igual(a, b, campo):
    if campo == 'ementa':
        return ' '.join((a or '').split()) == ' '.join((b or '').split())
    if campo in ('basicas', 'complementares'):
        return [' '.join(r.split()) for r in a or []] == [' '.join(r.split()) for r in b or []]
    return (a or '') == (b or '')


def diferencas(atual, novo):
    """O que a importação muda: {'novas': [chave], 'alteradas': [(chave, [campos])], 'removidas': [chave],
    'iguais': n}. O código só conta quando o PPC novo traz um (as optativas não têm)."""
    novas, alteradas, iguais = [], [], 0
    for chave, d in novo.items():
        if chave not in atual:
            novas.append(chave)
            continue
        campos = [c for c in CAMPOS if not _igual(atual[chave].get(c), d.get(c), c)
                  and not (c == 'codigo' and not d.get('codigo'))]
        if campos:
            alteradas.append((chave, campos))
        else:
            iguais += 1
    return {'novas': novas, 'alteradas': alteradas, 'removidas': [c for c in atual if c not in novo],
            'iguais': iguais}


class EmentarioPPC:
    def __init__(self, cfg, ementario, ofertas, executar=None):
        self.cfg = cfg
        self.ementario = ementario
        self.ofertas = ofertas
        self._executar = executar or _em_thread
        self.pasta = os.path.join(cfg.resultados_dir, 'importacao_ppc')

    # Edição -------------------------------------------------------------------------------------------------

    def disciplinas(self, curso):
        """As disciplinas da matriz (com ou sem ementa) e as do ementário fora dela (optativas), cada uma com
        os dados do ementário e os temas em que a ementa é dividida para a comparação."""
        ementario = self.ementario.do_curso(curso)
        lista, vistos = [], set()
        for c in self.ofertas.matriz(curso):
            if c['nome'] in vistos:
                continue
            vistos.add(c['nome'])
            lista.append({'chave': c['nome'], 'codigo': c['codigo'], 'fase': c['fase'], 'na_matriz': True,
                          'dados': ementario.get(c['nome']),
                          # "Optativa I" da matriz é uma vaga: a ementa é a da optativa oferecida no período
                          'vaga_optativa': bool(re.match(r'Optativa\b', c['nome'], re.IGNORECASE))})
        for chave, d in ementario.items():
            if chave not in vistos:
                lista.append({'chave': chave, 'codigo': d['codigo'], 'fase': None, 'na_matriz': False, 'dados': d,
                              'vaga_optativa': False})
        return lista

    def salvar(self, curso, chave, form, por, chave_antiga=''):
        chave = ' '.join((chave or '').split())
        ementa = ' '.join((form.get('ementa') or '').split())
        if not chave or not ementa:
            raise Invalido('Informe o nome da disciplina e a ementa.')
        dados = {'codigo': (form.get('codigo') or '').strip().upper(), 'ementa': ementa,
                 'basicas': referencias(form.get('basicas')), 'complementares': referencias(form.get('complementares'))}
        if chave_antiga and chave_antiga != chave and self.ementario.obter(curso, chave):
            raise Invalido('Já existe uma disciplina com esse nome no ementário.')
        self.ementario.salvar(curso, chave, dados, por, chave_antiga or None)

    @staticmethod
    def temas(ementa):
        return ppc_comparar.temas(ementa)

    # Importação de um PPC novo ------------------------------------------------------------------------------

    def _arquivo(self, curso):
        return os.path.join(self.pasta, f'{curso}.json')

    def _gravar(self, curso, estado):
        os.makedirs(self.pasta, exist_ok=True)
        temporario = self._arquivo(curso) + '.tmp'
        with open(temporario, 'w', encoding='utf-8') as arq:
            json.dump(estado, arq, ensure_ascii=False)
        os.replace(temporario, self._arquivo(curso))

    def importacao(self, curso):
        """A importação em andamento ou à espera de confirmação: {'situacao': 'processando'|'pronto'|'erro', ...},
        com as diferenças para o ementário atual quando pronta; None se não houver."""
        try:
            with open(self._arquivo(curso), encoding='utf-8') as arq:
                estado = json.load(arq)
        except (OSError, ValueError):
            return None
        if estado.get('situacao') == 'processando' and                 datetime.now() - datetime.fromisoformat(estado['iniciado_em']) > timedelta(minutes=15):
            estado.update(situacao='erro', erro='A importação foi interrompida (o sistema reiniciou?). Envie o PDF '
                                                'de novo.')
        if estado.get('situacao') == 'pronto':
            estado['diferencas'] = diferencas(self.ementario.do_curso(curso), estado['novo'])
        return estado

    def importar_pdf(self, curso, conteudo, nome_arquivo, por):
        """Guarda o PDF e extrai o ementário em segundo plano. Recusa se outra importação do curso está rodando."""
        atual = self.importacao(curso)
        if atual and atual.get('situacao') == 'processando':
            raise Invalido('Já há uma importação deste curso em andamento.')
        if not conteudo.startswith(b'%PDF'):
            raise Invalido('Envie o PDF do PPC.')
        os.makedirs(self.pasta, exist_ok=True)
        caminho = os.path.join(self.pasta, f'{curso}.pdf')
        with open(caminho, 'wb') as arq:
            arq.write(conteudo)
        estado = {'situacao': 'processando', 'arquivo': os.path.basename(nome_arquivo or 'PPC.pdf'), 'por': por,
                  'iniciado_em': datetime.now().isoformat(timespec='seconds')}
        self._gravar(curso, estado)

        def tarefa():
            try:
                itens = ementario_ppc.ler_pdf(caminho)
                if not itens:
                    raise Invalido('Nenhuma disciplina com ementa foi encontrada no PDF. Confira se é o PPC do curso, '
                                   'com o ementário.')
                matriz = [(c['codigo'], c['nome']) for c in self.ofertas.matriz(curso)]
                novo, avisos = ementario_ppc.montar(itens, matriz)
                estado.update(situacao='pronto', novo=novo, avisos=avisos)
            except Exception as erro:  # o PDF de outro formato não pode deixar a importação "processando" para sempre
                log.exception('Falha ao importar o PPC de %s', curso)
                estado.update(situacao='erro', erro=str(erro) if isinstance(erro, Invalido)
                              else 'Não foi possível ler o ementário deste PDF.')
            finally:
                if os.path.exists(caminho):
                    os.remove(caminho)
            estado['concluido_em'] = datetime.now().isoformat(timespec='seconds')
            self._gravar(curso, estado)
        self._executar(tarefa)

    def aplicar(self, curso, escolhidas, remover, por):
        """Aplica as disciplinas escolhidas (novas e alteradas) e tira as marcadas para sair. Devolve quantas
        mudaram."""
        estado = self.importacao(curso)
        if not estado or estado.get('situacao') != 'pronto':
            raise Invalido('Não há importação pronta para aplicar.')
        novo = estado['novo']
        atual = self.ementario.do_curso(curso)
        gravar = {}
        for chave in escolhidas:
            if chave in novo:
                dados = dict(novo[chave])
                if not dados.get('codigo') and chave in atual:  # optativa sem código no PPC: mantém o que havia
                    dados['codigo'] = atual[chave]['codigo']
                gravar[chave] = dados
        n = self.ementario.importar(curso, gravar, [c for c in remover if c in atual and c not in novo], por)
        self.descartar(curso)
        return n

    def descartar(self, curso):
        if os.path.exists(self._arquivo(curso)):
            os.remove(self._arquivo(curso))
