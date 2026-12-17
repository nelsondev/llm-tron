<template>
  <article class="panel workspace-card">
    <template v-if="$slots.header || $slots.actions">
      <header v-if="$slots.header" class="workspace-card__header"><slot name="header"/></header>
      <div class="workspace-card__body"><slot/></div>
      <footer v-if="$slots.actions" class="workspace-card__actions"><slot name="actions"/></footer>
    </template>
    <slot v-else/>
  </article>
</template>
