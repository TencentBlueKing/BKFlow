<template>
  <section
    v-if="!decision.is_mock && showProcess"
    class="decision-process">
    <strong v-if="hasHistory">{{ $t('决策历史') }}</strong>
    <details
      v-for="(attempt, index) in attempts"
      :key="index">
      <summary>
        <template v-if="hasHistory">
          {{ $t('第 {n} 次', { n: index + 1 }) }}
          <span v-if="index === attempts.length - 1">({{ $t('本次') }})</span>
          <span :class="attempt.status">{{ statuses[attempt.status] }}</span>
          <span v-if="attempt.selected_branch">
            {{ $t('分析建议') }} · {{ branchName(attempt.selected_branch) }}
          </span>
        </template>
        <template v-else>
          {{ $t('AI 决策过程') }}
        </template>
      </summary>
      <dl>
        <template v-if="attempt.error && hasHistory">
          <dt>{{ $t('分析失败') }}</dt>
          <dd
            class="failed"
            v-text="attempt.error" />
        </template>
        <dt>{{ $t('决策目标') }}</dt>
        <dd>{{ spec.goal }}</dd>
        <template v-if="attempt.facts.length">
          <dt>{{ $t('参考事实') }}</dt>
          <dd>
            <div
              v-for="(fact, i) in attempt.facts"
              :key="i">
              <strong>{{ variableName(fact.source) }}</strong>
              <span v-if="variableName(fact.source) !== fact.source">({{ fact.source }})</span>
              · {{ fact.summary }}
            </div>
          </dd>
        </template>
        <template v-else-if="attempt.evidence && attempt.evidence.length">
          <dt>{{ $t('参考信息') }}</dt>
          <dd>{{ attempt.evidence.map(variableName).join('、') }}</dd>
        </template>
        <template v-if="attempt.branches.length">
          <dt>{{ $t('分支判断') }}</dt>
          <dd>
            <div
              v-for="branch in attempt.branches"
              :key="branch.key"
              class="branch">
              <strong>{{ branchName(branch.key) }}</strong>
              <span :class="{ finished: branch.matched }">{{ branch.matched ? $t('命中') : $t('未命中') }}</span>
              <div>{{ branch.reason }}</div>
            </div>
          </dd>
        </template>
        <template v-if="(attempt.proposed_branch || attempt.selected_branch) === 'review'">
          <dt>{{ $t('兜底分支') }}</dt>
          <dd>{{ branchName('review') }} · {{ $t('无匹配或证据不足时建议进入此分支。') }}</dd>
        </template>
        <template v-else-if="attempt.branches.length">
          <dt>{{ $t('兜底分支') }}</dt>
          <dd>{{ branchName('review') }} · {{ $t('已命中业务分支，无需兜底。') }}</dd>
        </template>
        <template v-if="hasHistory && attempt.reason">
          <dt>{{ $t('判断依据') }}</dt>
          <dd>{{ attempt.reason }}</dd>
        </template>
      </dl>
    </details>
  </section>
</template>
<script>
  export default {
    name: 'DecisionProcess',
    props: {
      decision: { type: Object, required: true },
      spec: { type: Object, required: true },
      constants: { type: Object, required: true },
    },
    computed: {
      showProcess() {
        const { explanation, evidence, proposed_branch: proposed, selected_branch: selected } = this.decision;
        return this.hasHistory || explanation || evidence?.length || (proposed || selected) === 'review';
      },
      hasHistory() {
        return this.decision.history?.length > 1;
      },
      attempts() {
        const history = this.hasHistory ? this.decision.history : [this.decision];
        return history.map(attempt => ({
          ...attempt,
          facts: attempt.explanation?.facts || [],
          branches: attempt.explanation?.branches || [],
        }));
      },
      statuses() {
        return {
          finished: this.$t('分析成功'),
          failed: this.$t('分析失败'),
          running: this.$t('分析中'),
          pending: this.$t('等待分析'),
        };
      },
    },
    methods: {
      branchName(key) {
        return this.spec.branches.find(branch => branch.key === key)?.name || key;
      },
      variableName(key) {
        return this.constants[`\${${key}}`]?.name || this.constants[key]?.name || key;
      },
    },
  };
</script>
<style scoped lang="scss">
.decision-process {
  margin: 12px 0 18px;
  line-height: 22px;
  overflow-wrap: anywhere;
  details { margin-top: 6px; background: #f5f7fa; }
  summary { cursor: pointer; padding: 8px 12px; color: #3a84ff; }
  span { margin: 0 6px; color: #63656e; }
  strong { font-weight: 500; color: #313238; }
  dl { display: grid; grid-template-columns: 110px 1fr; gap: 8px; margin: 0; padding: 4px 16px 14px; }
  dt { color: #63656e; }
  dd { margin: 0; color: #313238; }
  .branch { display: grid; grid-template-columns: minmax(60px, 22%) auto 1fr; gap: 6px; }
  dd > div + div { margin-top: 6px; }
  .finished { color: #00875a; }
  .failed { color: #c42929; }
}
</style>
