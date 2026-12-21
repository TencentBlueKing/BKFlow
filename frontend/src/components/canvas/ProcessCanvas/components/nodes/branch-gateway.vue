<template>
  <div
    v-if="node.isDecision"
    class="node-item decision-node">
    <img
      class="ai-symbol"
      src="@/assets/images/ai-decision.svg"
      width="34"
      height="34"
      alt="">
    <div class="decision-caption">
      <strong :title="node.name">{{ node.name || i18n.t('AI 决策') }}</strong>
      <span>{{ i18n.t('AI 决策') }}</span>
      <span
        v-if="node.decisionPhase && node.status !== 'CREATED'"
        class="phase">{{ node.decisionPhase }}</span>
    </div>
  </div>
  <div
    v-else
    :class="[
      'node-item gateway-node',
      { 'fail-skip': node.status === 'FINISHED' && node.skip },
      { 'ready': node.ready }
    ]">
    <div class="bpmn-flow-icon common-icon-node-branchgateway" />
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
<style scoped lang="scss">
  .decision-node {
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 9px;
    width: 188px;
    height: 52px;
    box-sizing: border-box;
    background: white;
    box-shadow: 0 1px 3px #192f531a;
    border-radius: 8px;
    &:hover, &.running { box-shadow: 0 0 0 2px #3a84ff; }
    &.failed { box-shadow: 0 0 0 2px #ea3636; }
    &.finished { box-shadow: 0 0 0 2px #2dcb56; }
    &.suspended { box-shadow: 0 0 0 2px #ff9c01; }
    .phase { margin-left: 6px; }
    &.running .phase { color: #3a84ff; }
    &.failed .phase { color: #ea3636; }
    &.finished .phase { color: #14a876; }
    .ai-symbol { flex: none; pointer-events: none; }
    .decision-caption {
      min-width: 0;
      text-align: left;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      color: #979ba5;
      font-size: 12px;
      line-height: 18px;
      strong {
        display: block;
        font-size: 14px;
        line-height: 20px;
        font-weight: 500;
        color: #313238;
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
      }
    }
  }
</style>
