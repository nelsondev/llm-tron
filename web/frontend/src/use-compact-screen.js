import { onMounted, onUnmounted, ref } from 'vue'
export function useCompactScreen() {
  const compact=ref(false)
  let media
  const update=()=>{compact.value=!!media?.matches}
  onMounted(()=>{media=window.matchMedia('(max-width: 639px)');update();media.addEventListener('change',update)})
  onUnmounted(()=>media?.removeEventListener('change',update))
  return compact
}
