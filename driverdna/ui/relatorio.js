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
  // Volta de outro piloto: só dentro da app, porque é ela que guarda o ficheiro.
  if (parent !== window) todos('[data-so-app]').forEach(e => e.hidden = false);
  const envia = async (el, rota, corpo) => {
    const msg = el.closest('[data-painel]').querySelector('[data-ref-msg]');
    msg.textContent = 'A guardar...';
    try {
      const r = await (await fetch('../' + rota, {method: 'POST', body: JSON.stringify({carro: el.dataset.carro, pista: el.dataset.pista, ...corpo})})).json();
      if (!r.erro) sessionStorage.abre = 'rf';
      msg.textContent = r.erro || 'Feito. A comparação atualiza-se daqui a uns segundos.';
    } catch { msg.textContent = 'Não consegui guardar este ficheiro.'; }
  };
  document.addEventListener('change', async e => {
    const f = e.target.matches('[data-ref]') && e.target.files[0];
    if (f) envia(e.target, 'referencia', {nome: f.name, csv: await f.text()});
    e.target.matches('[data-ref]') && (e.target.value = '');
  });
  document.addEventListener('click', e => { const b = e.target.closest('[data-tira-ref]'); if (b) envia(b, 'referencia/tirar', {}); });
  if (sessionStorage.abre) {  // o relatório acabou de ser refeito por causa da referência: volta ao mesmo separador
    todos(`[data-abre=${sessionStorage.abre}]`).forEach(b => b.click());
    delete sessionStorage.abre;
  }
  addEventListener('hashchange', () => ir(location.hash.slice(1) || 'agora'));  // ligação direta, p.ex. ...html#folha
  ir(location.hash.slice(1) || 'agora');
})();
