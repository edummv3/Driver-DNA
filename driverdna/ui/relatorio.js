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
    todos('.contexto select:not([data-objetivo])').forEach(x => x.value = chave);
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
  document.addEventListener('change', e => { if (e.target.matches('.contexto select:not([data-objetivo])')) sessao(e.target.value); });
  // Volta de outro piloto: só dentro da app, porque é ela que guarda o ficheiro.
  if (parent !== window) { todos('[data-so-app]').forEach(e => e.hidden = false); todos('[data-so-ficheiro]').forEach(e => e.hidden = true); }
  // Para que é o setup: a app guarda e refaz o relatório sozinha.
  document.addEventListener('change', async e => {
    const s = e.target;
    if (!s.matches('[data-objetivo]')) return;
    const msg = s.closest('.contexto').querySelector('[data-obj-msg]');
    msg.className = 'calmo'; msg.textContent = 'A atualizar...';
    try {
      const r = await (await fetch('../objetivo', {method: 'POST', body: JSON.stringify({carro: s.dataset.carro, pista: s.dataset.pista, tipo: s.value})})).json();
      if (r.erro) throw 0;
    } catch { msg.className = 'mau'; msg.textContent = 'Não consegui guardar. Tenta outra vez.'; }
  });
  const envia = async (el, rota, corpo) => {
    const msg = el.closest('details').querySelector('[data-ref-msg]');
    msg.textContent = 'A guardar...';
    try {
      const r = await (await fetch('../' + rota, {method: 'POST', body: JSON.stringify({carro: el.dataset.carro, pista: el.dataset.pista, ...corpo})})).json();
      msg.textContent = r.erro || 'Feito. A app já está a usar isto.';
    } catch { msg.textContent = 'Não consegui guardar este ficheiro.'; }
  };
  document.addEventListener('change', async e => {
    const f = e.target.matches('[data-ref]') && e.target.files[0];
    if (f) envia(e.target, 'referencia', {nome: f.name, csv: await f.text()});
    e.target.matches('[data-ref]') && (e.target.value = '');
  });
  document.addEventListener('click', e => { const b = e.target.closest('[data-tira-ref]'); if (b) envia(b, 'referencia/tirar', {}); });
  // Garage 61: o piloto cola o token aqui uma vez; vai só para a app neste PC, que o guarda cifrado.
  const el = (tag, props = {}, ...filhos) => { const e = Object.assign(document.createElement(tag), props); e.append(...filhos); return e; };
  const g61 = async () => {
    const caixas = todos('[data-g61]');
    if (parent === window || !caixas.length) return;
    let e;
    try { e = await (await fetch('../garage61')).json(); } catch { return; }
    caixas.forEach(c => {
      const chave = JSON.stringify(e);
      if (c.dataset.estado === chave) return;
      c.dataset.estado = chave;
      const erro = el('p', {className: 'mau', role: 'status'});
      const pede = async (rota, corpo) => {
        erro.textContent = rota === 'desligar' ? '' : 'A testar a ligação...';
        try {
          const r = await (await fetch('../garage61/' + rota, {method: 'POST', body: JSON.stringify(corpo)})).json();
          erro.textContent = r.erro || ''; if (!r.erro) g61();
        } catch { erro.textContent = 'A app não respondeu. Tenta outra vez.'; }
      };
      if (e.ligado) {
        c.replaceChildren(el('p', {textContent: e.alcance}), el('p', {}, el('button', {textContent: 'Testar outra vez', onclick: () => pede('testar', {})}), ' ', el('button', {textContent: 'Desligar', onclick: () => pede('desligar', {})})), el('p', {className: 'calmo', textContent: e.nota}), erro);
        return;
      }
      const campo = el('input', {type: 'password', autocomplete: 'off', required: true, id: 'g61' + Math.random()});
      const f = el('form', {}, el('label', {htmlFor: campo.id, textContent: 'Chave da Garage 61 (token pessoal)'}), campo, el('button', {textContent: 'Ligar'}));
      f.onsubmit = ev => { ev.preventDefault(); pede('ligar', {token: campo.value}); campo.value = ''; };
      c.replaceChildren(f, erro);
    });
  };
  g61(); setInterval(g61, 5000);
  addEventListener('hashchange', () => ir(location.hash.slice(1) || 'agora'));  // ligação direta, p.ex. ...html#folha
  ir(location.hash.slice(1) || 'agora');
})();
