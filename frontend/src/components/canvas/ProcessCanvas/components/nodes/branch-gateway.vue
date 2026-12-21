<template>
  <div
    :class="[
      'node-item gateway-node',
      { 'fail-skip': node.status === 'FINISHED' && node.skip },
      { 'ready': node.ready }
    ]">
    <template v-if="node.isDecision">
      <svg
        class="ai-symbol"
        width="23"
        height="23"
        viewBox="0 0 24 24"
        :aria-label="i18n.t('AI 决策')">
        <path
          fill="currentColor"
          d="M10 3C11.4 10 13 11.6 20 13C13 14.4 11.4 16 10 23C8.6 16 7 14.4 0 13C7 11.6 8.6 10 10 3ZM19 0Q19.7 4.3 24 5Q19.7 5.7 19 10Q18.3 5.7 14 5Q18.3 4.3 19 0Z" />
      </svg>
      <span
        class="ai-label"
        :title="node.name">{{ node.name || i18n.t('AI 决策') }}</span>
    </template>
    <div
      v-else
      class="bpmn-flow-icon common-icon-node-branchgateway" />
  </div>
</template>
<script>
  import i18n from '@/config/i18n/index.js';

  export default {
    name: 'BranchGateway',
    props: {
      node: {
        type: Object,
        default: () => ({}),
      },
    },
    data() {
      return { i18n };
    },
  };
</script>
<style scoped>
  .ai-symbol {
    color: #3a84ff;
    vertical-align: middle;
  }
  .ai-label {
    position: absolute;
    top: 36px;
    left: 50%;
    transform: translateX(-50%);
    max-width: 128px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font: 12px/18px sans-serif;
    color: #63656e;
    background: #fff;
    pointer-events: none;
  }
</style>
