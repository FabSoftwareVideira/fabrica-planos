// Janelas de perfil e de avisos (details.perfil e details.sino): fecham com Esc ou clicando fora; uma de cada vez.
(() => {
  const janelas = [...document.querySelectorAll('.cabecalho .perfil, .cabecalho .sino')];
  janelas.forEach(j => j.addEventListener('toggle', () => {
    if (j.open) janelas.forEach(outra => { if (outra !== j) outra.open = false; });
  }));
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    janelas.forEach(j => { if (j.open) { j.open = false; j.querySelector('summary').focus(); } });
  });
  document.addEventListener('click', e => janelas.forEach(j => { if (!j.contains(e.target)) j.open = false; }));
})();

// Menu hambúrguer do cabeçalho (telas menores): abre e fecha o menu; fecha com Esc ou clicando fora.
(() => {
  const botao = document.querySelector('.menu-botao');
  const menu = document.getElementById('menu-principal');
  if (!botao || !menu) return;
  const abrir = aberto => {
    menu.classList.toggle('aberto', aberto);
    botao.setAttribute('aria-expanded', String(aberto));
    botao.setAttribute('aria-label', aberto ? 'Fechar menu' : 'Abrir menu');
    botao.querySelector('i').className = 'fas fa-' + (aberto ? 'times' : 'bars');
  };
  botao.addEventListener('click', () => abrir(!menu.classList.contains('aberto')));
  document.addEventListener('keydown', e => { if (e.key === 'Escape') abrir(false); });
  document.addEventListener('click', e => { if (!e.target.closest('.cabecalho')) abrir(false); });
})();
