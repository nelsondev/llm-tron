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

const response = document.querySelector('#response');
const sample = document.querySelector('#sample');
function validate() {
  let value;
  try { value = JSON.parse(response.value); } catch { value = undefined; }
  const parsed = value !== undefined;
  const category = typeof value?.category === 'string' && !!value.category.trim();
  const priority = typeof value?.priority === 'number';
  const passed = category && priority;
  const results = [parsed, category, priority, passed];
  document.querySelectorAll('.canvas output').forEach((node, index) => {
    const state = !parsed && index ? 'Skipped' : results[index] ? 'Pass' : 'Fail';
    node.dataset.state = state;
    node.textContent = state;
  });
  document.querySelector('#reason').textContent = !parsed ? 'Fix the JSON syntax to run both field checks.'
    : !category ? 'Enter a category such as billing.'
    : !priority ? 'Use a number for priority, such as 2.' : 'Both checks passed. The ticket has a category and a numeric priority.';
  sample.textContent = passed ? 'Load failing example →' : 'Load passing example →';
  sample.onclick = () => {
    response.value = JSON.stringify({category: passed ? '' : 'billing', priority: 2});
    validate();
  };
}
sample.hidden = false;
response.oninput = validate;
validate();
