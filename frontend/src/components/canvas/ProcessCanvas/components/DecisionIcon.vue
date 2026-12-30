<template>
  <svg
    class="decision-icon"
    xmlns="http://www.w3.org/2000/svg"
    :viewBox="framed ? '0 0 28 28' : '5 8 18 18'"
    fill="none"
    stroke="currentColor"
    stroke-linecap="round"
    stroke-linejoin="round">
    <g v-if="framed">
      <rect
        x=".5"
        y="4.5"
        width="27"
        height="19"
        rx="1.5" />
      <path
        d="M2 6h24v4H2z"
        stroke="none"
        fill="currentColor" />
    </g>
    <g
      :transform="framed ? 'translate(2.1 2.5) scale(.85)' : null"
      stroke-width="1.8">
      <path d="M7 17h3c4 0 3-4 7-4h4m-2.5-2.5L21 13l-2.5 2.5M11 17c3 0 2 4 6 4h3" />
      <circle
        cx="20"
        cy="21"
        r="1.7"
        stroke="none"
        fill="currentColor" />
    </g>
  </svg>
</template>

<script>
  export default {
    name: 'DecisionIcon',
    props: {
      framed: Boolean,
    },
  };
</script>

<style scoped>
  .decision-icon {
    display: block;
    pointer-events: none;
  }
</style>
