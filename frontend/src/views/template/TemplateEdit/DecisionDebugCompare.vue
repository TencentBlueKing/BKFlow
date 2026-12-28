<template>
  <table class="debug-compare">
    <thead>
      <tr>
        <th>{{ $t('对比结果') }}</th>
        <th
          v-for="(round, index) in rounds"
          :key="index">
          <select
            v-model="ids[index]"
            :aria-label="$t('对比列 {n}', { n: index + 1 })">
            <option
              v-for="item in history"
              :key="item.id"
              :disabled="item.id === ids[1 - index]"
              :value="item.id">
              {{ $t('第 {n} 次', { n: item.id }) }} · {{ item.mode === 'real' ? $t('真实决策') : $t('模拟决策') }}
            </option>
          </select>
        </th>
      </tr>
    </thead>
    <tbody>
      <tr>
        <th>{{ $t('请求耗时') }}</th>
        <td
          v-for="round in rounds"
          :key="round.id">
          {{ round.duration }} ms
        </td>
      </tr>
      <tr>
        <th>{{ $t('判断结果') }}</th>
        <td
          v-for="round in rounds"
          :key="round.id">
          <span
            v-if="round.error"
            class="failed">{{ $t('调试失败') }} · {{ round.error }}</span>
          <template v-else>
            <strong>{{ round.name }}</strong>
            <div>{{ round.result.reason }}</div>
            <small v-if="round.mode === 'real' && !round.result.explanation">
              {{ $t('未返回分支理由') }}
            </small>
          </template>
        </td>
      </tr>
      <tr>
        <th colspan="3">
          {{ $t('输入差异') }}
        </th>
      </tr>
      <tr
        v-for="row in inputs"
        :key="row.key"
        :class="{ changed: row.values[0] !== row.values[1] }">
        <th :title="row.key">
          {{ row.name }}
        </th>
        <td
          v-for="(value, index) in row.values"
          :key="index">
          <span class="input-value">{{ value == null ? '—' : value }}</span>
        </td>
      </tr>
      <tr>
        <th colspan="3">
          {{ $t('分支判断') }}
        </th>
      </tr>
      <tr
        v-for="branch in spec.branches"
        :key="'branch-' + branch.key">
        <th :title="branch.key">
          {{ branch.name }}
        </th>
        <td
          v-for="round in rounds"
          :key="round.id">
          <template v-if="round.result">
            <strong v-if="round.result.selected_branch === branch.key">{{ $t('命中') }}</strong>
            <span v-else>{{ branch.key === 'review' ? $t('未使用') : $t('未命中') }}</span>
            <div>{{ reason(round, branch.key) }}</div>
          </template>
          <span v-else>—</span>
        </td>
      </tr>
    </tbody>
  </table>
</template>
<script>
  export default {
    name: 'DecisionDebugCompare',
    props: {
      history: { type: Array, required: true },
      spec: { type: Object, required: true },
      constants: { type: Object, required: true },
    },
    data() {
      return { ids: [this.history[1].id, this.history[0].id] };
    },
    computed: {
      rounds() {
        return this.ids.map(id => this.history.find(item => item.id === id));
      },
      inputs() {
        const rows = [];
        if (this.rounds.some(round => round.mode === 'real')) {
          this.spec.context.forEach(key => rows.push({
            key,
            name: this.constants[key]?.name || key,
            values: this.rounds.map(round => round.inputs[key]),
          }));
        }
        if (this.rounds.some(round => round.mode === 'mock')) {
          rows.push({
            key: 'mock-branch',
            name: this.$t('模拟分支'),
            values: this.rounds.map(round => this.spec.branches.find(b => b.key === round.branchKey)?.name || round.branchKey || null),
          });
        }
        return rows;
      },
    },
    methods: {
      reason(round, key) {
        if (round.mode === 'mock') return '';
        const branch = round.result.explanation?.branches?.find(item => item.key === key);
        return branch?.reason || (round.result.selected_branch === key ? round.result.reason : '');
      },
    },
  };
</script>
<style scoped lang="scss">
.debug-compare {
  width: 100%;
  table-layout: fixed;
  border-collapse: collapse;
  text-align: left;
  font-size: 13px;
  line-height: 20px;
  th, td { padding: 8px; border-bottom: 1px solid #eaebf0; vertical-align: top; overflow-wrap: anywhere; }
  th { font-weight: 500; color: #313238; }
  thead th:first-child { width: 22%; }
  thead, th[colspan] { background: #f0f1f5; }
  select { width: 100%; height: 30px; border: 1px solid #c4c6cc; background: white; color: #313238; }
  .input-value { white-space: pre-wrap; }
  .changed { background: #fff6e6; }
  strong { color: #00875a; font-weight: 500; }
  .failed { color: #c42929; }
}
</style>
