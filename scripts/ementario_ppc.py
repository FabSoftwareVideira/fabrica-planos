"""Extrai o ementário de um PPC (texto do PDF) para app/armazenamento/ementarios/<CURSO>.json, usado na avaliação
para comparar a ementa e as referências de cada plano com as do PPC (avaliacao/ppc_comparar.py).

Uso (dentro do contêiner da aplicação, que tem o pdfplumber):
    python scripts/ementario_ppc.py PPC.pdf INFO > app/armazenamento/ementarios/INFO.json

O formato esperado é o do ementário dos PPCs do IFC: cada componente começa em "Componente Curricular", seguido
do nome ("LÍNGUA PORTUGUESA (1º ano) - 90h"), de "Ementa:", de "Bibliografia" (básica) e de "Bibliografia
complementar", com as referências numeradas ("1. AUTOR. Título..."). Confira o resultado: nomes que não
batem com a matriz (armazenamento/ppc.py) ficam com a chave do PPC e são avisados no stderr."""
import json
import re
import sys
import unicodedata

sys.path.insert(0, '.')
from app.armazenamento import ppc  # noqa: E402

MINUSCULAS = {'a', 'à', 'ao', 'aos', 'as', 'às', 'da', 'das', 'de', 'do', 'dos', 'e', 'em', 'na', 'no', 'o',
              'os', 'para', 'com', 'sob'}
ROMANOS = {1: 'I', 2: 'II', 3: 'III', 4: 'IV'}
INICIO_EMENTARIO = re.compile(r'^\s*[\d.]*\s*Ement[áa]rio\s*$', re.MULTILINE)
EMENTA = re.compile(r'^\s*Ementa\s*:\s*', re.IGNORECASE)
DIVISAO = re.compile(r'^\s*(COMPONENTES CURRICULARES|[\d.]+\s+Componentes curriculares)', re.IGNORECASE)
FIM_EMENTARIO = re.compile(r'^\s*4\.8\.?\s|^\s*5\.\s+Avalia', re.MULTILINE)
PAGINA = re.compile(r'^\s*\d{1,3}\s*$')
REF = re.compile(r'^\s*(\[\d{1,2}\]|\d{1,2}\s*[.)-]?)\s*(?=[A-ZÀ-Ý])')  # "1. AUTOR", "1 AUTOR", "[1] AUTOR"
AUTOR = re.compile(r'^\s*[A-ZÀ-Ý]{2,}[A-ZÀ-Ý \-]*[,.;]')  # sem numeração: "SEVERINO, A. J. ..."



def normalizar(texto):
    texto = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.sub(r'[^a-z0-9 ]+', ' ', texto).split())


def _referencias(bloco):
    linhas = [l for l in bloco.splitlines() if l.strip() and not PAGINA.match(l)]
    inicio = REF if any(REF.match(l) for l in linhas) else AUTOR  # numeradas ou não
    refs, atual = [], []
    for linha in linhas:
        if inicio.match(linha):
            if atual:
                refs.append(' '.join(atual))
            atual = [REF.sub('', linha).strip()]
        elif atual:
            atual.append(linha.strip())
    if atual:
        refs.append(' '.join(atual))
    return refs


def _nome(cabecalho):
    """'LÍNGUA PORTUGUESA (1º ano) - 90h' -> ('LÍNGUA PORTUGUESA', 1)."""
    texto = ' '.join(cabecalho.split())
    ano = re.search(r'\((\d)\s*[º°o]?\s*ano\)', texto, re.IGNORECASE)
    nome = re.sub(r'\(.*?\)|[-–]\s*\d+\s*h\b.*$', '', texto).strip(' -–')
    return nome, int(ano.group(1)) if ano else None


def _cabecalho(linhas, i):
    """Índice e texto do nome do componente. Ele vem depois de "Componente Curricular" (ou na mesma linha:
    "Componente Curricular: LIBRAS"), às vezes com o objetivo entre o nome e a ementa; sem esse marcador, é a
    linha antes de "Ementa:". Números de página no meio são pulados."""
    for j in range(i - 1, max(i - 9, -1), -1):
        if linhas[j].strip().lower().startswith('componente curricular'):
            if ':' in linhas[j]:
                return j, linhas[j].split(':', 1)[1].strip()
            k = j + 1
            while k < i and PAGINA.match(linhas[k]):
                k += 1
            return j, linhas[k].strip()
        if EMENTA.match(linhas[j]) or re.match(r'^\s*Bibliografia', linhas[j], re.IGNORECASE):
            break
    j = i - 1
    while j >= 0 and PAGINA.match(linhas[j]):
        j -= 1
    return j, linhas[j].strip()


def extrair(texto):
    ini = INICIO_EMENTARIO.search(texto)
    texto = texto[ini.start():] if ini else texto
    fim = FIM_EMENTARIO.search(texto)
    linhas = (texto[:fim.start()] if fim else texto).splitlines()
    linhas = [l for l in linhas if not DIVISAO.match(l)]
    ementas = [i for i, l in enumerate(linhas) if EMENTA.match(l)]
    cabecalhos = [_cabecalho(linhas, i) for i in ementas]
    saida = []
    for k, i in enumerate(ementas):
        nome, ano = _nome(cabecalhos[k][1])
        fim_bloco = cabecalhos[k + 1][0] if k + 1 < len(ementas) else len(linhas)
        resto = '\n'.join([EMENTA.sub('', linhas[i])] + linhas[i + 1:fim_bloco])
        resto = re.sub(r'^\s*Componente Curricular.*$', '', resto, flags=re.MULTILINE | re.IGNORECASE)
        bib = re.search(r'^\s*Bibliografia(\s+b[áa]sica)?\s*:?\s*$', resto, re.MULTILINE | re.IGNORECASE)
        comp = re.search(r'^\s*Bibliografia\s+complementar\s*:?\s*$', resto, re.MULTILINE | re.IGNORECASE)
        texto_ementa = resto[:bib.start() if bib else len(resto)]
        texto_ementa = re.split(r'Conte[úu]dos integradores|Temas? transversa', texto_ementa, flags=re.IGNORECASE)[0]
        texto_ementa = ' '.join(l for l in texto_ementa.splitlines() if not PAGINA.match(l))
        texto_ementa = ' '.join(texto_ementa.split())
        if not nome or texto_ementa.lower().startswith('conforme definida'):
            continue  # optativas institucionais (LIBRAS, línguas): a ementa está em outro PPC
        basicas = _referencias(resto[bib.end():comp.start() if comp else len(resto)]) if bib else []
        complementares = _referencias(resto[comp.end():]) if comp else []
        saida.append({'nome_ppc': nome, 'ano': ano, 'ementa': texto_ementa,
                      'basicas': basicas, 'complementares': complementares})
    return saida


def titulo(nome):
    """'LEGISLAÇÃO APLICADA À INFORMÁTICA' -> 'Legislação Aplicada à Informática' (II, III e 3D ficam)."""
    palavras = []
    for i, p in enumerate(nome.split()):
        if re.fullmatch(r'[IVX]+|\d+[A-Za-z]?', p, re.IGNORECASE) and (p.isupper() or p[0].isdigit()):
            palavras.append(p.upper())
        elif i and p.lower() in MINUSCULAS:
            palavras.append(p.lower())
        elif p.isupper() or p.istitle() or p.islower():
            palavras.append(p[:1].upper() + p[1:].lower())
        else:
            palavras.append(p)  # misto (Front-End, UX): como está
    return ' '.join(palavras)


def chave_da_matriz(item, matriz, usados):
    """O nome da disciplina na matriz: igual ao do PPC, ou com o ano em romano (Artes do 1º ano -> Artes I)."""
    base = normalizar(item['nome_ppc'])
    candidatos = [base]
    if item['ano']:
        candidatos.insert(0, f"{base} {ROMANOS[item['ano']].lower()}")
    for nome_matriz in matriz:
        n = normalizar(nome_matriz)
        if n in candidatos or n.replace('lingua estrangeira ', '') in candidatos:
            if nome_matriz not in usados:
                return nome_matriz
    return None


# Formato em tabela -------------------------------------------------------------------------------------------
ROTULOS = [
    ('componente', re.compile(r'^Componente\s+Curricular', re.IGNORECASE)),
    ('ementa', re.compile(r'^Ementa\b', re.IGNORECASE)),
    ('complementares', re.compile(r'^(Bibliografia\s+)?Complementar\s*$', re.IGNORECASE)),
    ('basicas', re.compile(r'^Bibliografia(\s+B[áa]sica)?\s*$', re.IGNORECASE)),
]
CARGA = re.compile(r'Carga\s+Hor[áa]ria|^\d+\s*h(oras)?$', re.IGNORECASE)


def _rotulo(celula):
    texto = ' '.join((celula or '').split())
    for nome, padrao in ROTULOS:
        if padrao.match(texto):
            return nome
    return None


def extrair_tabelas(linhas):
    """linhas: as linhas de todas as tabelas do PDF, na ordem, cada uma uma lista de células (texto). A célula
    com rótulo diz o campo; as linhas sem rótulo (o texto que continua, inclusive na página seguinte) vão para o
    último campo."""
    saida, atual, campo = [], None, None
    for celulas in linhas:
        celulas = [' '.join((c or '').split()) if i == 0 else (c or '') for i, c in enumerate(celulas)]
        rotulos = [_rotulo(c) for c in celulas]
        rotulo = next((r for r in rotulos if r), None)
        resto = [c for c, r in zip(celulas, rotulos) if c.strip() and not r]
        if rotulo == 'componente':
            # "Componente Curricular | Pré-Cálculo | Carga Horária | 60h", ou tudo numa célula só
            nome = ' '.join(c for c in resto if not CARGA.search(' '.join(c.split())))
            junto = ' '.join(c for c in celulas if c.strip())
            if not nome.strip():
                nome = re.sub(r'^Componente\s+Curricular|Carga\s+Hor[áa]ria.*$', '', ' '.join(junto.split()),
                              flags=re.IGNORECASE)
            carga = re.search(r'(\d+)\s*h', ' '.join(c for c in celulas if CARGA.search(' '.join(c.split()))))
            nome = re.sub(r'\s+\d+\s*h?$', '', ' '.join(nome.split()))  # "... VIII 60": a carga na mesma célula
            atual = {'nome_ppc': nome.strip(' -–:'), 'ano': None, 'carga': int(carga.group(1)) if carga else None,
                     'ementa': '', 'basicas': '', 'complementares': ''}
            saida.append(atual)
            campo = 'componente'  # o nome pode continuar na linha de baixo ("PEDAGOGIA E PROFISSÃO" | "DOCENTE")
            continue
        if atual is None:
            continue
        if not rotulo and len(resto) >= 2:
            atual = campo = None  # outra tabela, já fora do ementário ("Estágio Curricular | 405h")
            continue
        if campo == 'componente' and not rotulo:
            nome = ' '.join(c for c in resto if not CARGA.search(' '.join(c.split())))
            atual['nome_ppc'] = ' '.join((atual['nome_ppc'] + ' ' + nome).split())
            continue
        if rotulo == 'basicas' and campo == 'basicas' and not re.search(r'B[áa]sica', ' '.join(celulas)):
            rotulo = 'complementares'  # "Bibliografia" e, na página seguinte, "Complementar": a básica já veio
        if rotulo:
            campo = rotulo
        if campo and resto:
            atual[campo] += '\n' + '\n'.join(resto)
    for item in saida:
        item['ementa'] = ' '.join(item['ementa'].split())
        item['basicas'] = _referencias(item['basicas'])
        item['complementares'] = _referencias(item['complementares'])
    return [i for i in saida if i['nome_ppc'] and i['ementa']]


def linhas_das_tabelas(caminho):
    import pdfplumber
    linhas = []
    with pdfplumber.open(caminho) as pdf:
        for pagina in pdf.pages:
            for tabela in pagina.extract_tables():
                linhas.extend(tabela)
    return linhas


def parecido_na_matriz(item, matriz, usados):
    """O nome da matriz que tem todas as palavras do nome do PPC, ou o contrário (Trabalho de Curso -> Trabalho
    de Conclusão de Curso); entre esses, o mais parecido."""
    paradas = {'a', 'ao', 'da', 'das', 'de', 'do', 'dos', 'e', 'em', 'na', 'no', 'para'}
    def radicais(texto):  # "educativo" e "educativos", "arte" e "artes" (variações no PPC) valem o mesmo
        return {p.rstrip("s")[:7] for p in normalizar(texto).split() if p not in paradas}

    alvo = radicais(item['nome_ppc'])
    melhor, nota = None, 0
    for nome in matriz:
        palavras = radicais(nome)
        if nome in usados or not alvo or not (alvo <= palavras or palavras <= alvo):
            continue
        j = len(alvo & palavras) / len(alvo | palavras)
        if j > nota:
            melhor, nota = nome, j
    return melhor if nota >= 0.6 else None


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    caminho, curso = sys.argv[1], sys.argv[2]
    if caminho.lower().endswith('.pdf'):
        itens = extrair_tabelas(linhas_das_tabelas(caminho))  # ementário em tabela
        if not itens:
            import pdfplumber
            with pdfplumber.open(caminho) as pdf:
                itens = extrair('\n'.join((p.extract_text() or '') for p in pdf.pages))
    elif caminho.lower().endswith('.json'):  # linhas das tabelas já extraídas do PDF
        with open(caminho, encoding='utf-8') as arq:
            itens = extrair_tabelas(json.load(arq))
    else:
        with open(caminho, encoding='utf-8') as arq:
            itens = extrair(arq.read())
    matriz = [d[2] for d in ppc.MATRIZES.get(curso, [])]
    codigos = {d[2]: d[1] for d in ppc.MATRIZES.get(curso, [])}
    # Na matriz pelo nome igual (ou com o ano em romano); depois, pelo nome parecido
    saida, usados = {}, set()
    chaves = []
    for item in itens:
        chaves.append(chave_da_matriz(item, matriz, usados))
        usados.add(chaves[-1])
    for i, item in enumerate(itens):
        if not chaves[i]:
            chaves[i] = parecido_na_matriz(item, matriz, usados)
            if chaves[i]:
                usados.add(chaves[i])
                print(f"Pelo nome parecido: {item['nome_ppc']} -> {chaves[i]}", file=sys.stderr)
    for item, chave in zip(itens, chaves):
        if not chave:
            chave = titulo(item['nome_ppc'])  # optativa: pelo nome
            if chave in saida and item.get('carga'):
                chave += f" ({item['carga']}h)"  # o mesmo nome com outra carga horária
            print('Fora da matriz:', chave, file=sys.stderr)
        saida[chave] = {'codigo': codigos.get(chave, ''), 'ementa': item['ementa'],
                        'basicas': item['basicas'], 'complementares': item['complementares']}
    for nome in matriz:
        if nome not in usados:
            print('Sem ementa no PPC:', nome, file=sys.stderr)
    json.dump(saida, sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == '__main__':
    main()
