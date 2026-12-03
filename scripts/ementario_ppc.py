"""Gera o ementário de um curso a partir do PDF do PPC (a carga inicial em app/armazenamento/ementarios/), com o
mesmo extrator da importação pela coordenação (app/avaliacao/ementario_ppc.py).

Uso (dentro do contêiner da aplicação, que tem o pdfplumber; o PDF dentro do repositório):
    python scripts/ementario_ppc.py PPC.pdf CC > app/armazenamento/ementarios/CC.json

Também aceita o texto do PDF (.txt) ou as linhas das tabelas já extraídas (.json). Os avisos (disciplinas casadas
pelo nome parecido, fora da matriz ou sem ementa) saem no stderr."""
import json
import sys

sys.path.insert(0, '.')
from app.armazenamento import ppc  # noqa: E402
from app.avaliacao import ementario_ppc as e  # noqa: E402


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    caminho, curso = sys.argv[1], sys.argv[2]
    if caminho.lower().endswith('.pdf'):
        itens = e.ler_pdf(caminho)
    elif caminho.lower().endswith('.json'):
        with open(caminho, encoding='utf-8') as arq:
            itens = e.extrair_tabelas(json.load(arq))
    else:
        with open(caminho, encoding='utf-8') as arq:
            itens = e.extrair(arq.read())
    saida, avisos = e.montar(itens, [(d[1], d[2]) for d in ppc.MATRIZES.get(curso, [])])
    for aviso in avisos:
        print(aviso, file=sys.stderr)
    json.dump(saida, sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == '__main__':
    main()
