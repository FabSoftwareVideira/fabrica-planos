// Comportamentos comuns a todas as páginas (carregado em base.html):
// - ajuda contextual: o botão "?" (paginas/comum.py: ajuda) abre e fecha a explicação; Esc ou um clique fora fecha;
// - janelas (<dialog>): botões com data-abrir="id" abrem a janela; ao fechar, o foco volta ao botão que a abriu;
// - avisos depois de uma ação (?aviso= ou ?erro= no endereço): o foco vai para o aviso, que o leitor de tela lê;
// - tour do primeiro acesso: a janela #tour abre sozinha uma vez por navegador (data-tour = nome do tour).
(() => {
  // Ajuda contextual ------------------------------------------------------------------------------------------
  const fecharAjudas = (exceto) => document.querySelectorAll('.ajuda-botao[aria-expanded="true"]').forEach(b => {
    if (b === exceto) return;
    b.setAttribute('aria-expanded', 'false');
    document.getElementById(b.getAttribute('aria-controls')).hidden = true;
  });
  document.addEventListener('click', e => {
    const botao = e.target.closest('.ajuda-botao');
    if (!botao) {
      if (!e.target.closest('.ajuda-balao')) fecharAjudas();
      return;
    }
    e.preventDefault(); e.stopPropagation();
    const aberto = botao.getAttribute('aria-expanded') === 'true';
    fecharAjudas(botao);
    botao.setAttribute('aria-expanded', String(!aberto));
    document.getElementById(botao.getAttribute('aria-controls')).hidden = aberto;
  });
  // Esc fecha a ajuda aberta. Na fase de captura e marcando o evento como usado: outros atalhos de Esc (como o
  // "Voltar" do relatório) não agem junto
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    const aberto = document.querySelector('.ajuda-botao[aria-expanded="true"]');
    if (aberto) { e.preventDefault(); fecharAjudas(); aberto.focus(); }
  }, true);

  // Janelas: abrir pelo botão e devolver o foco a ele ao fechar ----------------------------------------------
  const abrir = (dialogo, origem) => {
    if (!dialogo || dialogo.open) return;
    dialogo._origem = origem || document.activeElement;
    dialogo.showModal();
    const primeiro = dialogo.querySelector('[autofocus]') || dialogo.querySelector('input,select,textarea,button');
    if (primeiro) primeiro.focus();
  };
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-abrir]');
    if (b) { e.preventDefault(); abrir(document.getElementById(b.dataset.abrir), b); return; }
    const fechar = e.target.closest('[data-fechar]');
    if (fechar) fechar.closest('dialog').close();
  });
  document.addEventListener('close', e => {
    const d = e.target;
    if (d instanceof HTMLDialogElement && d._origem && document.contains(d._origem)) d._origem.focus();
  }, true);

  document.addEventListener('DOMContentLoaded', () => {
    // Avisos depois de uma ação: o foco vai para o aviso (o leitor de tela o lê na hora)
    const q = new URLSearchParams(location.search);
    if (q.get('aviso') || q.get('erro')) {
      const aviso = document.querySelector('main .br-message');
      if (aviso) { aviso.tabIndex = -1; aviso.focus({ preventScroll: false }); }
    }

    // Tour do primeiro acesso: passos na janela #tour, um de cada vez
    const tour = document.getElementById('tour');
    if (!tour) return;
    const passos = [...tour.querySelectorAll('.tour-passo')];
    const anterior = tour.querySelector('[data-tour-anterior]'), proximo = tour.querySelector('[data-tour-proximo]');
    const contador = tour.querySelector('.tour-contador');
    let atual = 0;
    const mostrar = (i) => {
      atual = Math.max(0, Math.min(i, passos.length - 1));
      passos.forEach((p, n) => { p.hidden = n !== atual; });
      anterior.disabled = atual === 0;
      proximo.textContent = atual === passos.length - 1 ? 'Concluir' : 'Próximo';
      contador.textContent = `${atual + 1} de ${passos.length}`;
      const titulo = passos[atual].querySelector('h3');
      if (titulo) { titulo.tabIndex = -1; titulo.focus(); }
    };
    anterior.onclick = () => mostrar(atual - 1);
    proximo.onclick = () => (atual === passos.length - 1 ? tour.close() : mostrar(atual + 1));
    const chave = 'tour-visto:' + (tour.dataset.tour || 'geral');
    tour.addEventListener('close', () => { try { localStorage.setItem(chave, '1'); } catch (e) { /* sem armazenamento */ } });
    document.querySelectorAll('[data-abrir="tour"]').forEach(b => b.addEventListener('click', () => mostrar(0)));
    let visto = true;
    try { visto = localStorage.getItem(chave) === '1'; } catch (e) { /* sem armazenamento: não insiste */ }
    if (!visto) { mostrar(0); abrir(tour, document.querySelector('[data-abrir="tour"]')); }
  });
})();
