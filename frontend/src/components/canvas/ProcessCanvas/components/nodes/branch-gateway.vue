<template>
  <div
    :class="[
      'node-item gateway-node',
      { 'fail-skip': node.status === 'FINISHED' && node.skip },
      { 'ready': node.ready }
    ]">
    <strong
      v-if="node.isDecision"
      class="ai-symbol">AI</strong>
    <div
      v-else
      class="bpmn-flow-icon common-icon-node-branchgateway" />
  </div>
</template>
<script>
  export default {
    name: 'BranchGateway',
    props: {
      node: {
        type: Object,
        default: () => ({}),
      },
    },
  };
</script>
<style scoped>
  .ai-symbol {
    color: #7053de;
    font-size: 13px;
  }
</style>
