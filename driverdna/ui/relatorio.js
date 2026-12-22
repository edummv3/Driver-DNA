// Separadores do relatório. Dentro da app, a barra de cima chama ir('folha'); fora dela, o relatório tem a sua.
(() => {
  const todos = (s, r = document) => [...r.querySelectorAll(s)];
  const marca = (bs, b) => bs.forEach(x => x.setAttribute('aria-selected', x === b));
  const ANTIGOS = {setup: 'folha', pista: 'agora', conducao: 'agora'};  // nomes dos ecrãs da versão anterior
  window.ir = q => {
    q = ANTIGOS[q] || q;
    if (!todos('.sessao:not([hidden]) > [data-ecra]').some(e => e.dataset.ecra === q)) q = 'agora';
    todos('[data-ecra]').forEach(e => e.hidden = e.dataset.ecra !== q);
    marca(todos('.seps button'), todos('.seps button').find(b => b.dataset.ir === q));
    history.replaceState(null, '', '#' + q);
    scrollTo(0, 0);
    if (parent !== window && parent.ecraDoRelatorio) parent.ecraDoRelatorio(q);
  };
  // chave: "carro|pista"; mostra essa sessão se existir
  window.sessao = chave => {
    const s = todos('.sessao').find(x => x.dataset.chave === chave);
    if (!s) return false;
    todos('.sessao').forEach(x => x.hidden = x !== s);
    todos('.contexto select').forEach(x => x.value = chave);
    return true;
  };
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-ir]');
    if (b) return ir(b.dataset.ir);
    const t = e.target.closest('[data-abre]');
    if (!t) return;
    const grupo = t.parentElement, raiz = grupo.closest('[data-grupo]');
    marca([...grupo.children], t);
    todos('[data-painel]', raiz).forEach(p => p.hidden = p.dataset.painel !== t.dataset.abre);
  });
  document.addEventListener('change', e => { if (e.target.matches('.contexto select')) sessao(e.target.value); });
  addEventListener('hashchange', () => ir(location.hash.slice(1) || 'agora'));  // ligação direta, p.ex. ...html#folha
  ir(location.hash.slice(1) || 'agora');
})();
