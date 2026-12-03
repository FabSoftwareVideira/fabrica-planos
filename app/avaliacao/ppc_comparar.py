"""Compara a ementa e as referências do plano com as do PPC do curso: o ementário que a coordenação mantém no
sistema (armazenamento/ementario.py), que começa com o extraído do PPC vigente (armazenamento/ementarios/*.json).

A comparação é feita por regra, sem a IA: o modelo local não é confiável para dizer se dois textos longos têm os
mesmos temas, e a regra é sempre a mesma e diz exatamente o que falta.

- Ementa: a do PPC é dividida em temas (pelos pontos, ponto e vírgula e marcadores). Um tema está no plano se a
  maior parte das suas palavras (comparadas pelo radical, sem acentos) aparece na ementa do plano. Isso aceita
  outra ordem, pontuação ou pequenas mudanças de redação, e aponta os temas que faltam.
- Referências: cada referência do PPC é procurada no plano pelo sobrenome do primeiro autor e pelas palavras do
  título (a edição e a editora podem mudar). As básicas do plano devem vir da bibliografia básica do PPC; as
  complementares só são informadas."""
import json
import os
import re
import unicodedata
from functools import lru_cache

PASTA = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'armazenamento', 'ementarios')

COBERTURA_MINIMA = 0.8  # fração dos temas da ementa do PPC que o plano precisa ter
TEMA_PRESENTE = 0.6  # fração das palavras de um tema que precisam estar no plano
TITULO_PRESENTE = 0.6  # fração das palavras do título de uma referência

PARADAS = set('''a ao aos as com como da das de do dos e em entre na nas no nos o os ou para pela pelas pelo pelos
por que se sem sob sobre sua suas seu seus um uma uns umas the and of to in for with estudo nocoes nocao
introducao conceitos conceito basicos basicas basico basica fundamentos aspectos'''.split())


def _sem_acento(texto):
    return unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode().lower()


def normalizar(texto):
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', _sem_acento(texto)).split())


def _radicais(texto):
    """Palavras significativas pelo radical (6 letras): 'programação' e 'programas' viram 'progra'."""
    return {p[:6] for p in normalizar(texto).split() if len(p) >= 3 and p not in PARADAS and not p.isdigit()}


# De onde vem o ementário de cada curso: a fábrica (app/fabrica.py) aponta para o banco (armazenamento/ementario.py),
# que a coordenação mantém. Sem ela (scripts e testes), vale a carga inicial dos arquivos JSON.
FONTE = None


@lru_cache(maxsize=None)
def ementario_inicial(curso):
    caminho = os.path.join(PASTA, f'{curso}.json')
    if not curso or not re.fullmatch(r'[A-Z]{2,6}', curso) or not os.path.isfile(caminho):
        return {}
    with open(caminho, encoding='utf-8') as arq:
        return json.load(arq)


def _ementario(curso):
    return FONTE(curso) if FONTE else ementario_inicial(curso)


def encontrar(identificacao):
    """(nome no PPC, dados) da disciplina do plano, pelo código do SIGAA ou pelo nome; None se o curso não tem
    ementário ou a disciplina não está nele."""
    if not identificacao:
        return None
    ementario = _ementario(identificacao.get('sigla_curso') or '')
    if not ementario:
        return None
    codigo = (identificacao.get('codigo') or '').split('-')[0]
    nome = normalizar(identificacao.get('disciplina'))
    for chave, dados in ementario.items():
        if codigo and dados.get('codigo') == codigo:
            return chave, dados
    for chave, dados in ementario.items():
        if normalizar(chave) == nome:
            return chave, dados
    # Nome um pouco diferente no SIGAA ("Língua Portuguesa e Literatura I"): o mais parecido, se bem parecido
    alvo = set(nome.split()) - PARADAS
    melhor, nota = None, 0
    for chave, dados in ementario.items():
        palavras = set(normalizar(chave).split()) - PARADAS
        if not alvo or not palavras:
            continue
        # O número romano (I, II, III) tem que bater: Artes I não é Artes II
        if {p for p in palavras if re.fullmatch('[ivx]+', p)} != {p for p in alvo if re.fullmatch('[ivx]+', p)}:
            continue
        # Todas as palavras de um nome dentro do outro, e o mais parecido entre esses
        if not (palavras <= alvo or alvo <= palavras):
            continue
        j = len(alvo & palavras) / len(alvo | palavras)
        if j > nota:
            melhor, nota = (chave, dados), j
    return melhor if nota >= 0.6 else None


def temas(ementa):
    partes = re.split(r'[.;]\s+|[.;]$|\s+-\s*(?=[A-ZÀ-Ý])|^\s*-\s*|\n\s*-\s*', ementa or '')
    return [' '.join(p.split()).strip(' -:,') for p in partes if len(_radicais(p)) >= 1]


def comparar_ementa(ementa_plano, ementa_ppc):
    plano = _radicais(ementa_plano)
    lista = temas(ementa_ppc)
    faltando = []
    for tema in lista:
        palavras = _radicais(tema)
        if len(palavras & plano) / len(palavras) < TEMA_PRESENTE:
            faltando.append(tema)
    cobertura = 1 - len(faltando) / len(lista) if lista else 1.0
    return {'cobertura': round(cobertura, 2), 'temas': len(lista), 'faltando': faltando}


def _autor_e_titulo(referencia):
    """('halliday', {'fundam', 'fisica'}) de 'HALLIDAY, David; ... Fundamentos de física: v. 1: mecânica. 8. ed.'"""
    sobrenome = normalizar(re.split(r'[,.;(]', referencia, maxsplit=1)[0]).split()
    sobrenome = sobrenome[-1] if sobrenome else ''
    titulo = ''
    texto = re.sub(r'\((org|orgs|coord|coords|ed|eds|autor)\.?\)\.?', '.', referencia, flags=re.IGNORECASE)
    for parte in re.split(r'\.\s+', texto)[1:]:
        # Pula o resto dos autores ("C.; OLIVEIRA, A", iniciais) até o título
        if len(parte) > 12 and ';' not in parte and not re.match(r'^[A-ZÀ-Ý]{2,}[A-ZÀ-Ý ]*,', parte):
            titulo = parte
            break
    ordem = normalizar(titulo)
    palavras = sorted(_radicais(titulo), key=lambda p: ordem.find(p))[:6]  # as primeiras do título
    return sobrenome, set(palavras)


def referencia_no_texto(referencia, texto):
    sobrenome, titulo = _autor_e_titulo(referencia)
    norm = normalizar(texto)
    if not sobrenome or not re.search(r'\b' + re.escape(sobrenome) + r'\b', norm):
        return False
    if not titulo:
        return True
    return len(titulo & _radicais(texto)) / len(titulo) >= TITULO_PRESENTE


def separar_referencias(texto):
    """(básicas, complementares): o texto das referências do plano, dividido no título das complementares."""
    m = re.search(r'Refer[êe]ncias\s+Complementares', texto or '', re.IGNORECASE)
    return (texto[:m.start()], texto[m.end():]) if m else (texto or '', '')


def _sem_quebra_por_item(bloco):
    """No SIGAA cada referência quebra em linhas e o tipo (Livro, Outros) cai no meio: junta tudo."""
    return ' '.join(re.sub(r'^\s*(Livro|Outros|Peri[oó]dico|Site|Artigo)\s*$', '', bloco or '',
                           flags=re.MULTILINE | re.IGNORECASE).split())


def comparar_referencias(texto_plano, ppc):
    basico, complementar = (_sem_quebra_por_item(b) for b in separar_referencias(texto_plano))
    tudo = basico + ' ' + complementar
    return {
        'basicas_do_ppc_no_plano': [r for r in ppc.get('basicas', []) if referencia_no_texto(r, basico)],
        'basicas_do_ppc_em_qualquer_parte': [r for r in ppc.get('basicas', []) if referencia_no_texto(r, tudo)],
        'complementares_do_ppc_no_plano': [r for r in ppc.get('complementares', [])
                                           if referencia_no_texto(r, tudo)],
    }


def comparar(identificacao, secoes):
    """Os dados do PPC da disciplina e a comparação com o plano, para os detalhes e para as regras; None se
    não há ementário para a disciplina."""
    achado = encontrar(identificacao)
    if not achado:
        return None
    nome, ppc = achado
    return {
        'curso': identificacao.get('sigla_curso') or '',
        'disciplina': nome,
        'ementa': ppc.get('ementa', ''),
        'basicas': ppc.get('basicas', []),
        'complementares': ppc.get('complementares', []),
        'comparacao_ementa': comparar_ementa(secoes.get('ementa', ''), ppc.get('ementa', '')),
        'comparacao_referencias': comparar_referencias(secoes.get('referencias', ''), ppc),
    }
