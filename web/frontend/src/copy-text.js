// Clipboard API is restricted to secure contexts; retain copying on local HTTP.
export async function copyText(value) {
  if (navigator.clipboard?.writeText) {
    try { await navigator.clipboard.writeText(value); return } catch { /* Try the fallback. */ }
  }
  const input = document.createElement('textarea')
  input.value = value
  input.style.position = 'fixed'
  input.style.opacity = '0'
  document.body.appendChild(input)
  const previous = document.activeElement
  input.focus()
  input.select()
  try {
    if (!document.execCommand('copy')) throw new Error('Copy failed')
  } finally {
    input.remove()
    previous?.focus()
  }
}
