const reduced = matchMedia('(prefers-reduced-motion: reduce)');
function reveal(element, delay = 0) {
  if (reduced.matches) return;
  element.animate([{ opacity: 0.45, transform: 'translateY(8px)' },
    { opacity: 1, transform: 'translateY(0)' }],
    { duration: 400, delay, easing: 'ease-out', fill: 'backwards' });
}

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
  reveal(steps[index]);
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
  // Keep paths alive when a resize occurs during a test.
  let cursor = 0;
  function connect(from,to,stage,state) {
    const [x,y] = point(from), [a,b] = point(to);
    const mx = (a+x)/2, my = (b+y)/2;
    const controls = vertical ? [x,my,a,my] : [mx,y,mx,b];
    const d = 'M'+[x,y]+' C'+[...controls,a,b];
    for (const kind of ['wire','spark']) {
      let path = wires.children[cursor++];
      if (!path) {
        path = document.createElementNS(wires.namespaceURI,'path');
        path.setAttribute('class',kind);
        path.setAttribute('pathLength','100');
        wires.append(path);
      }
      path.setAttribute('d',d);
      path.dataset.state = state;
      path.style.setProperty('--delay', stage * 440 + 'ms');
    }
  }
  const state = id => nodes[id].querySelector('output').dataset.state;
  inputs.forEach((el,i) => connect(outputs[i ? 1 : 0],el,i ? 1 : 0,
    i && state(1) === 'Fail' ? 'Skipped' : 'Input'));
  links.forEach((id,i) => {
    if (id !== null) connect(outputs[id],sockets[i],2,state(id));
  });
  while (wires.children.length > cursor) wires.lastChild.remove();
}

let queuedRun;
function runGraph() {
  clearTimeout(queuedRun);
  board.classList.remove('running');
  if (pending !== null || reduced.matches) return;
  // Restart all branches on the same clock, including consecutive runs.
  void board.offsetWidth;
  board.classList.add('running');
}

const examples = [
  {
    task: 'Require a category and numeric priority.',
    samples: [response.defaultValue, '{"category":"billing","priority":2}'],
    transform: 'Parse JSON',
    fields: [['Nonempty field', 'category'], ['Field type', 'priority · number']],
    evaluate(text) {
      let ticket;
      try { ticket = JSON.parse(text); } catch { return null; }
      return ['Pass', ticket?.category === tickets[comparison].category,
        typeof ticket?.priority === 'number'];
    }
  },
  {
    task: 'Keep a notification between 12 and 40 characters.',
    samples: ['Your package is ready for pickup at the front desk.', 'Pick up your package at the front desk.'],
    transform: 'Text length',
    fields: [['Compare number', '≥ 12 characters'], ['Compare number', '≤ 40 characters']],
    evaluate(text) {
      const length = [...text].length;
      return [length + ' characters', length >= 12, length <= 40];
    }
  },
  {
    task: 'Return exactly three comma-separated tags including outdoor.',
    samples: ['outdoor,hiking,boots,waterproof', 'outdoor,hiking,boots'],
    transform: 'Split text',
    fields: [['JavaScript expression', 'value.length === 3'], ['List contains', 'outdoor']],
    evaluate(text) {
      const tags = text.split(',');
      return [tags.length + ' items', tags.length === 3, tags.includes('outdoor')];
    }
  }
];
const buttons = document.querySelectorAll('.examples button');
const sample = document.querySelector('#sample');
let example = examples[0];

function update(event) {
  const result = example.evaluate(response.value);
  const parsed = result !== null;
  const checks = result?.slice(1) ?? [false, false];
  const active = links.filter(id => id !== null).map(id => checks[id-2]);
  const pass = gate.selectedIndex ? active.some(Boolean) : active.every(Boolean);
  const states = [parsed,...checks,pass];
  board.querySelectorAll('output').forEach((el,i) => {
    const skipped = (i && !parsed) || (i === 3 && !active.length);
    el.textContent = el.closest('.node').dataset.state = el.dataset.state = skipped ? 'Skipped' : states[i] ? 'Pass' : 'Fail';
  });
  if (parsed) nodes[1].querySelector('output').textContent = result[0];
  sample.textContent = response.value === example.samples[1] ? 'Load original answer' : (example.alternate || 'Load corrected answer');
  outputs.slice(2).forEach((el,i) => el.setAttribute('aria-pressed',pending === i+2));
  reason.textContent = pending !== null ? 'Choose a result input to connect. Escape cancels.'
    : !active.length ? 'Connect a check to a result input.'
    : !parsed ? 'Invalid JSON. Field checks skipped.'
    : (pass ? 'Pass' : 'Fail') + ' · ' + active.filter(Boolean).length + ' of ' + active.length + ' connected checks passed.';
  draw();
  if (event?.type === 'input') {
    board.classList.remove('running');
    clearTimeout(queuedRun);
    queuedRun = setTimeout(runGraph, 260);
  } else runGraph();
}
response.oninput = update;
gate.onchange = update;
document.querySelector('#run-test').onclick = () => {
  pending = null;
  update();
  if (reduced.matches) reason.textContent = 'Test complete · ' + reason.textContent;
};
sample.onclick = () => {
  response.value = example.samples[response.value === example.samples[1] ? 0 : 1];
  update();
};
function loadGraph(index) {
  example = examples[index];
  buttons.forEach((button,i) => button.setAttribute('aria-pressed', i === index));
  document.querySelector('#task').textContent = example.task;
  nodes[1].querySelector('strong').textContent = example.transform;
  example.fields.forEach(([name, detail], i) => {
    const node = nodes[i+2];
    node.querySelector('strong').textContent = name;
    node.querySelector('code').textContent = detail;
    const label = name + ' ' + detail + ' output';
    outputs[i+2].setAttribute('aria-label', label);
    outputs[i+2].title = label;
  });
  links = [2,3];
  pending = null;
  response.value = example.samples[0];
  gate.selectedIndex = 0;
  update();
}
buttons.forEach((button,i) => button.onclick = () => loadGraph(i));
document.querySelector('#reset').onclick = () => loadGraph(examples.indexOf(example));
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') { pending = null; update(); }
});
const observer = new ResizeObserver(draw);
[board,...nodes].forEach(el => observer.observe(el));
mobile.onchange = draw;

// Advance only while the illustrated run is in view.
const journey = document.querySelector('.journey');
const stages = journey.querySelectorAll('.pipeline button');
const frames = journey.querySelectorAll('article');
const playback = document.querySelector('#playback');

let stage = 0;
let playing = !reduced.matches;
let visible = false;
let timer;

function showStage(index) {
  stage = index;
  stages.forEach((button, i) => {
    button.setAttribute('aria-pressed', i === stage);
    frames[i].setAttribute('aria-hidden', i !== stage);
  });
}

function syncPlayback() {
  clearInterval(timer);
  playback.hidden = false;
  playback.textContent = playing ? 'Ⅱ Pause' : '▷ Play';
  journey.classList.toggle('paused', !playing);
  if (playing && visible && !document.hidden) {
    timer = setInterval(() => showStage((stage + 1) % stages.length), 8000);
  }
}

stages.forEach((button, i) => {
  button.onclick = () => {
    playing = false;
    syncPlayback();
    showStage(i);
  };
});
playback.onclick = () => {
  playing = !playing;
  syncPlayback();
};
reduced.addEventListener('change', () => {
  playing = !reduced.matches;
  syncPlayback();
});
document.addEventListener('visibilitychange', syncPlayback);
showStage(0);
new IntersectionObserver(([entry]) => {
  visible = entry.intersectionRatio >= 0.45;
  syncPlayback();
}, { threshold: 0.45 }).observe(journey);

// Illustrative checkpoint data. The chart uses 100 steps per horizontal interval.
const trials = [...document.querySelectorAll('.trial-buttons button')];
const curves = document.querySelectorAll('.curves path');
const marker = document.querySelector('.study circle');
const trialNotes = [
  [8, 'Loss is still falling at the end of the run. A longer budget could be worth testing.'],
  [16, 'Lowest loss in this study. Check the answers before choosing the adapter.'],
  [32, 'Loss rose after step 300. Training longer did not improve this trial.']
];
trials.forEach((button, index) => {
  button.onclick = () => {
    trials.forEach((item, i) => {
      item.setAttribute('aria-pressed', i === index);
      curves[i].classList.toggle('active', i === index);
    });
    reveal(document.querySelector('.trial-info'));
    const [x,y] = [[380,90],[312,132],[244,120]][index];
    marker.setAttribute('cx', x);
    marker.setAttribute('cy', y);
    const [rank,note] = trialNotes[index];
    const step = [500, 400, 300][index];
    document.querySelector('.trial-info strong').textContent =
      'Rank ' + rank + ' · Best loss ' + ((180-y)/100).toFixed(2) + ' at step ' + step;
    document.querySelector('.trial-info p').textContent = note;
    selectedTrial = index;
    showComparison();
  };
});

// Each trial has an illustrative output for each held-out validation prompt.
const tickets = [
  {
    prompt: 'Can you resend my invoice?',
    base: 'Contact billing.',
    category: 'billing',
    answers: [['billing','low'], ['billing',3], ['account access',3]]
  },
  {
    prompt: 'I reset my password but still can’t sign in.',
    base: 'Try requesting a new sign-in link.',
    category: 'account access',
    answers: [['account access','high'], ['billing',2], ['account access',2]]
  }
];
let selectedTrial = 1;
let comparison = 0;
function showComparison() {
  const ticket = tickets[comparison];
  const [category,priority] = ticket.answers[selectedTrial];
  const answer = JSON.stringify({category,priority});
  const trial = 'Trial ' + (selectedTrial + 1);
  const matches = category === ticket.category;
  const numeric = typeof priority === 'number';
  const review = document.querySelector('.review');
  review.querySelector('h3').textContent = '“' + ticket.prompt + '”';
  const [base,adapter] = review.querySelectorAll('code');
  base.textContent = ticket.base;
  adapter.textContent = answer;
  review.querySelector('.answers div:last-child small').textContent = trial + ' adapter';
  review.querySelector('strong').textContent = ticket.category;
  review.querySelector('p:last-child').textContent = !matches
    ? 'The JSON looks right, but this ticket would go to the wrong team. Check the category against the reference.'
    : !numeric ? 'The team is right, but the router needs a number for priority.'
    : 'The adapter chose the right team and returned a numeric priority. Try another ticket to see whether it holds up.';
  document.querySelector('#chosen').textContent = trial + ' · Rank ' + trialNotes[selectedTrial][0];
  examples[0].task = trial + ' · ' + ticket.prompt;
  examples[0].fields[0] = ['Compare values', 'category = ' + ticket.category];
  examples[0].samples = [answer, JSON.stringify({
    category: matches && numeric ? '' : ticket.category,
    priority: numeric ? priority : 2
  })];
  examples[0].alternate = matches && numeric ? 'Try a missing category' : 'Load corrected answer';
  loadGraph(0);
}
document.querySelector('#swap').onclick = () => {
  comparison = 1 - comparison;
  showComparison();
  document.querySelectorAll('.answers div').forEach((item,i) => reveal(item,i*90));
};
document.querySelector('#inspect').onclick = () => loadGraph(0);
showComparison();

const entrance = new IntersectionObserver((entries, observer) => {
  for (const entry of entries) {
    if (!entry.isIntersecting) continue;
    observer.unobserve(entry.target);
    if (entry.target === board) runGraph();
    else reveal(entry.target);
  }
}, {threshold: 0.18});
document.querySelectorAll('.hero > div, section h2, .columns > div, .board, .network, .study, .review, .exports, .guide')
  .forEach(item => entrance.observe(item));

// Cubics with evenly spaced vertical controls let the light follow scroll Y exactly.
const route = document.querySelector('.route');
const stops = [...route.querySelectorAll('a')];
const titles = stops.map(link => document.querySelector(link.hash).querySelector('h2,h3'));
const lights = route.querySelectorAll('i');
const trail = route.querySelector('#trail');
route.hidden = false;
let anchors = [];
let scheduled = false;

function layoutRoute() {
  const rect = route.getBoundingClientRect();
  const center = rect.width * .44;
  const spread = rect.width * .24;
  anchors = titles.map((title,i) => {
    const box = title.getBoundingClientRect();
    const y = box.top + box.height/2 - rect.top;
    stops[i].style.left = center + 'px';
    stops[i].style.top = y + 'px';
    return y;
  });
  let path = 'M' + center + ' ' + anchors[0];
  for (let i=1; i<anchors.length; i++) {
    const start = anchors[i-1], end = anchors[i];
    if (i !== 4) {
      path += ' V' + end;
      continue;
    }
    const h = (end-start)/6;
    for (const side of [-1,1]) {
      const x = center + side*spread;
      path += ' M' + [center,start] + ' C' + [center,start+h,x,start+2*h,x,start+3*h]
        + ' C' + [x,end-2*h,center,end-h,center,end];
    }
  }
  trail.setAttribute('d',path);
  trackRoute();
}

function trackRoute() {
  scheduled = false;
  const y = Math.min(anchors.at(-1), Math.max(anchors[0],
    innerHeight * .42 - route.getBoundingClientRect().top));
  const index = anchors.findLastIndex(anchor => anchor <= y);
  route.querySelector('#progress rect').setAttribute('height', reduced.matches ? anchors[index] : y);
  const t = 1 - Math.abs(2 * (y - anchors[3]) / (anchors[4] - anchors[3]) - 1);
  const fork = t > 0 ? t*t*(3-2*t) : 0;
  lights.forEach((light,i) => {
    light.hidden = reduced.matches || (i === 1 && !fork);
    const x = 44 + (i ? -24 : 24)*fork;
    light.style.left = x + '%';
    light.style.transform = 'translateY(' + y + 'px)';
  });
  stops.forEach((stop,i) => {
    stop.classList.toggle('passed',i<index);
    if (i === index) stop.setAttribute('aria-current','step');
    else stop.removeAttribute('aria-current');
  });
}
window.addEventListener('scroll', () => {
  if (!scheduled) requestAnimationFrame(trackRoute);
  scheduled = true;
}, {passive:true});
reduced.addEventListener('change',trackRoute);
const routeResize = new ResizeObserver(layoutRoute);
stops.forEach(link => routeResize.observe(document.querySelector(link.hash)));
routeResize.observe(route);
layoutRoute();
