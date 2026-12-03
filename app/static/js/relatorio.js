// Relatório: atalhos de teclado e revalidação do plano.

// Atalhos: Esc volta ao dashboard, ← e → passam para o plano anterior/próximo.
document.addEventListener('keydown', e => {
  if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;  // Esc que fechou uma ajuda não volta
  if (e.target.closest('input,textarea,select')) return;
  const a = document.querySelector('.nav a[data-tecla="' + e.key + '"]');
  if (a) location.href = a.href;
});

// Revalida o plano (atualiza a validação atual), acompanha /status e recarrega o relatório ao terminar.
const botao = document.getElementById('revalidar');
const rotuloRevalidar = botao && botao.innerHTML;
if (botao) botao.onclick = async () => {
  botao.disabled = true; botao.textContent = 'Revalidando…';
  let r, d = {};
  try { r = await fetch('/validar?arquivo=' + encodeURIComponent(botao.dataset.arquivo), { method: 'POST' }); d = await r.json(); }
  catch { r = { ok: false }; d = { mensagem: 'Sem conexão com o servidor' }; }
  if (!r.ok) { alert(d.mensagem || d.erro || 'Não foi possível revalidar'); botao.disabled = false; botao.innerHTML = rotuloRevalidar; return; }
  const esperar = async () => {
    try { const s = await (await fetch('/status')).json(); if (!s.rodando) { location.reload(); return; } } catch {}
    setTimeout(esperar, 2000);
  };
  esperar();
};

// Checklist da revisão: cada item marcado vira uma linha do comentário ("- Campo: observação da IA"), sem apagar
// o que o revisor já escreveu; ele ajusta o texto antes de registrar.
const inserir = document.getElementById('inserir-ajustes');
if (inserir) inserir.onclick = () => {
  const comentario = document.getElementById('comentario');
  const linhas = [...document.querySelectorAll('.item-ajuste:checked')]
    .map(c => `- ${c.value}: ${c.dataset.obs || 'revisar este campo.'}`)
    .filter(l => !comentario.value.includes(l));
  if (!linhas.length) return;
  const atual = comentario.value.trim();
  comentario.value = (atual ? atual + '\n' : 'Ajustes necessários:\n') + linhas.join('\n');
  comentario.focus();
  comentario.setSelectionRange(comentario.value.length, comentario.value.length);
};
