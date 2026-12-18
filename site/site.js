document.querySelectorAll('[data-copy]').forEach((button) => {
  button.addEventListener('click', async () => {
    const code = document.getElementById(button.dataset.copy);
    const original = button.innerHTML;
    try {
      await navigator.clipboard.writeText(code.textContent);
      button.textContent = 'Copied ✓';
    } catch {
      const selection = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(code);
      selection.removeAllRanges();
      selection.addRange(range);
      button.textContent = 'Selected — copy manually';
    }
    window.setTimeout(() => { button.innerHTML = original; }, 2500);
  });
});

const steps = [...document.querySelectorAll('[data-step]')];
const tabs = document.querySelector('.tabs');
function showStep(index) {
  steps.forEach((step, i) => {
    step.hidden = i !== index;
    tabs.children[i].setAttribute('aria-pressed', i === index);
  });
}
steps.forEach((step, index) => {
  const button = document.createElement('button');
  button.textContent = step.dataset.step;
  button.onclick = () => showStep(index);
  tabs.append(button);
  const next = step.querySelector('[data-next]');
  if (next) {
    next.hidden = false;
    next.onclick = () => {
      showStep(index + 1);
      tabs.children[index + 1].focus();
    };
  }
});
tabs.hidden = false;
showStep(0);

const board = document.querySelector('.board');
const nodes = [...board.querySelectorAll('.node')];
const wires = document.querySelector('#wires');
const response = document.querySelector('#response');
const gate = board.querySelector('select');
const reason = document.querySelector('#reason');
const mobile = matchMedia('(max-width:960px)');
let links = [2, 3];
let pending = null;

function port(index, input, label, click) {
  const el = document.createElement(click ? 'button' : 'span');
  el.className = 'port' + (input ? ' input' : '') + (click ? '' : ' fixed');
  if (click) {
    el.setAttribute('aria-label', label);
    el.title = label;
    el.onclick = click;
  }
  nodes[index].append(el);
  return el;
}
const outputs = nodes.slice(0,4).map((node,i) => port(i,false,
  node.querySelector('strong').textContent + ' output', i < 2 ? null : () => {
    pending = pending === i ? null : i;
    update();
  }));
const inputs = [1,2,3].map(i => port(i,true));
const sockets = [0,1].map(i => port(4,true,'Result input ' + (i+1),() => {
  if (pending !== null && links[1-i] === pending) links[1-i] = links[i];
  links[i] = pending;
  pending = null;
  update();
}));

function draw() {
  const vertical = mobile.matches;
  sockets.forEach((el,i) => {
    el.style.top = vertical ? '0' : (35+i*30)+'%';
    el.style.left = vertical ? (30+i*40)+'%' : '0';
  });
  const bounds = board.getBoundingClientRect();
  function point(el) {
    const rect = el.getBoundingClientRect();
    return [rect.left + rect.width/2 - bounds.left, rect.top + rect.height/2 - bounds.top - board.clientTop];
  }
  wires.replaceChildren();
  function connect(from,to) {
    const [x,y] = point(from), [a,b] = point(to);
    const mx = (a+x)/2, my = (b+y)/2;
    const controls = vertical ? [x,my,a,my] : [mx,y,mx,b];
    const path = document.createElementNS(wires.namespaceURI,'path');
    path.setAttribute('d', 'M'+[x,y]+' C'+[...controls,a,b]);
    path.setAttribute('stroke','#77d9aa');
    path.setAttribute('stroke-width','2');
    wires.append(path);
  }
  inputs.forEach((el,i) => connect(outputs[i ? 1 : 0],el));
  links.forEach((id,i) => { if (id !== null) connect(outputs[id],sockets[i]); });
}

function update() {
  let value;
  try { value = JSON.parse(response.value); } catch { value = undefined; }
  const parsed = value !== undefined;
  const checks = [typeof value?.category === 'string' && !!value.category.trim(), typeof value?.priority === 'number'];
  const active = links.filter(id => id !== null).map(id => checks[id-2]);
  const pass = gate.selectedIndex ? active.some(Boolean) : active.every(Boolean);
  const states = [parsed,...checks,pass];
  board.querySelectorAll('output').forEach((el,i) => {
    const skipped = (i && !parsed) || (i === 3 && !active.length);
    el.textContent = el.dataset.state = skipped ? 'Skipped' : states[i] ? 'Pass' : 'Fail';
  });
  outputs.slice(2).forEach((el,i) => el.setAttribute('aria-pressed',pending === i+2));
  reason.textContent = pending !== null ? 'Choose a result input to connect. Escape cancels.'
    : !active.length ? 'Connect a check to a result input.'
    : !parsed ? 'Invalid JSON. Field checks skipped.'
    : (pass ? 'Pass' : 'Fail') + ' · ' + active.filter(Boolean).length + ' of ' + active.length + ' connected checks passed.';
  draw();
}
response.oninput = gate.onchange = update;
document.querySelector('#sample').onclick = () => {
  response.value = response.value === response.defaultValue ? '{"category":"billing","priority":2}' : response.defaultValue;
  update();
};
document.querySelector('#reset').onclick = () => {
  links = [2,3];
  pending = null;
  response.value = response.defaultValue;
  gate.selectedIndex = 0;
  update();
};
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') { pending = null; update(); }
});
const observer = new ResizeObserver(draw);
[board,...nodes].forEach(el => observer.observe(el));
mobile.onchange = draw;
update();
