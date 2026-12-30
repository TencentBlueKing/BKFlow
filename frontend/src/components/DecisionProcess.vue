<template>
  <section
    v-if="!decision.is_mock && (selected || facts.length || references.length)"
    class="decision-process">
    <h4 v-if="!compact">
      {{ $t('决策过程') }}
    </h4>
    <dl>
      <template v-if="!compact && !targets">
        <dt>{{ $t('决策目标') }}</dt>
        <dd>{{ spec.goal }}</dd>
      </template>
      <template v-if="facts.length">
        <dt>{{ $t(decision.explanation.verified ? '输入摘录' : '模型摘要') }}</dt>
        <dd>
          <div
            v-for="(fact, i) in facts"
            :key="i">
            <span class="reference">
              {{ variableName(fact.source) }}
              <template v-if="variableName(fact.source) !== fact.source">
                ({{ fact.source }})
              </template>
            </span>
            {{ fact.summary }}
          </div>
        </dd>
      </template>
      <template v-else-if="references.length">
        <dt>{{ $t('参考信息') }}</dt>
        <dd>{{ references.map(variableName).join('、') }}</dd>
      </template>
    </dl>
    <table v-if="selected">
      <thead>
        <tr>
          <th>{{ $t('分支名称') }}</th>
          <th v-if="targets">
            {{ $t('下一节点') }}
          </th>
          <th>{{ $t('判断结果') }}</th>
          <th class="reason">
            {{ $t('判断依据') }}
          </th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="branch in spec.branches"
          :key="branch.key"
          :class="{ chosen: branch.key === selected }">
          <td :title="branch.key">
            {{ branch.name }}
            <small v-if="branch.key === 'review'">{{ $t('兜底') }}</small>
          </td>
          <td v-if="targets">
            {{ targets[branch.key] || '—' }}
          </td>
          <td>
            <template v-if="branch.key === selected">
              <span aria-hidden="true">✓</span> {{ $t('命中') }}
            </template>
            <template v-else>
              {{ branch.key === 'review' ? $t('未使用') : $t('未命中') }}
            </template>
          </td>
          <td>{{ branchReason(branch.key) }}</td>
        </tr>
      </tbody>
    </table>
  </section>
</template>
<script>
  export default {
    name: 'DecisionProcess',
    props: {
      decision: { type: Object, required: true },
      spec: { type: Object, required: true },
      constants: { type: Object, required: true },
      targets: { type: Object, default: null },
      compact: Boolean,
    },
    computed: {
      selected() {
        return this.decision.proposed_branch || this.decision.selected_branch;
      },
      facts() {
        return this.decision.explanation?.facts || [];
      },
      references() {
        return this.decision.evidence || [];
      },
    },
    methods: {
      branchReason(key) {
        if (key === 'review') {
          return this.selected === key
            ? this.$t('无匹配或证据不足时建议进入此分支。')
            : this.$t('已命中业务分支，无需兜底。');
        }
        return this.decision.explanation?.branches?.find(item => item.key === key)?.reason || '—';
      },
      variableName(key) {
        return this.constants[`\${${key}}`]?.name || this.constants[key]?.name || key;
      },
    },
  };
</script>
<style scoped lang="scss">
.decision-process {
  margin: 16px 0;
  color: #313238;
  line-height: 22px;
  overflow-wrap: anywhere;
  h4 { margin: 0 0 16px; padding-left: 10px; border-left: 3px solid #3a84ff; font-size: 15px; }
  dl { display: grid; grid-template-columns: 84px minmax(0, 1fr); gap: 12px; margin: 0 0 16px; }
  dt, small { color: #63656e; }
  dd { margin: 0; }
  dd > div + div { margin-top: 6px; }
  .reference { display: inline-block; padding: 1px 8px; margin-right: 6px; background: #edf4ff; color: #1763c5; border-radius: 2px; }
  table { width: 100%; table-layout: fixed; border-collapse: collapse; }
  th, td { padding: 10px 12px; text-align: left; border-bottom: 1px solid #eaebf0; }
  th { font-weight: 400; background: #f0f1f5; }
  .reason { width: 46%; }
  .chosen { background: #effaf6; }
  .chosen td:not(:last-child) { color: #00875a; font-weight: 600; }
}
</style>
