<template>
  <div class="decision-record">
    <header>
      <img
        src="@/assets/images/ai-decision.svg"
        width="28"
        height="28"
        alt="">
      <strong>{{ $t('AI 决策') }} · {{ gate.name }}</strong>
      <bk-button
        v-if="canRetry && info.action"
        class="right"
        theme="primary"
        :loading="busy"
        @click="$emit('retry')">
        {{ info.action === 'redecide' ? $t('重新决策') : $t('重试选路') }}
      </bk-button>
    </header>
    <article>
      <nav>
        <button
          v-for="(label, index) in tabs"
          :key="label"
          :class="{ active: index === tab }"
          @click="tab = index">
          {{ label }}
        </button>
      </nav>
      <template v-if="tab === 0">
        <bk-alert
          v-if="info.error"
          type="warning"
          :title="info.error" />
        <h4>
          {{ $t('执行概况') }} <small :class="step.state">{{ phase }}</small>
          <bk-button
            v-if="info.error"
            text
            class="right"
            @click="showFailureLog">
            {{ $t('查看日志') }}
          </bk-button>
        </h4>
        <div class="stages">
          <span>{{ $t('读取输入') }}</span>
          <span
            v-for="row in stages"
            :key="row.name"
            :class="row.status">{{ row.name }}</span>
        </div>
        <div class="overview">
          <span>{{ $t('决策智能体') }}</span> {{ $t('BKFlow 内置智能体') }}
          <span>{{ $t('耗时') }}</span> {{ duration(step.elapsed_time) }}
        </div>
        <table>
          <thead><tr><th>{{ $t('阶段') }}</th><th>{{ $t('开始时间') }}</th><th>{{ $t('耗时') }}</th><th>{{ $t('状态') }}</th></tr></thead>
          <tbody>
            <tr
              v-for="row in stages"
              :key="row.name">
              <td>{{ row.name }}</td><td>{{ row.start || '—' }}</td>
              <td>{{ duration(row.elapsed) }}</td>
              <td :class="row.status">
                {{ statusText(row.status, row.route) }}
              </td>
            </tr>
          </tbody>
        </table>
        <h4>{{ $t('决策详情') }}</h4>
        <dl>
          <dt>{{ $t('分析建议') }}</dt><dd>{{ nameOf(info.proposed_branch) || '—' }}</dd>
          <dt>{{ $t('选中分支') }}</dt>
          <dd
            v-if="info.selected_branch"
            class="FINISHED">
            {{ nameOf(info.selected_branch) }} → {{ target(info.selected_branch) }}
          </dd>
          <dd v-else>
            {{ $t('尚未选中') }}
          </dd>
          <dt v-if="info.reason || info.phase === 'analyzing'">
            {{ $t('判断依据') }}
          </dt><dd v-if="info.reason || info.phase === 'analyzing'">
            {{ info.reason || $t('等待智能体返回结果') }}
          </dd>
          <dt v-if="evidence.length">
            {{ $t('参考信息') }}
          </dt><dd v-if="evidence.length">
            {{ evidence.join('、') }}
          </dd>
          <dt v-if="info.decision_id">
            {{ $t('决策编号') }}
          </dt><dd v-if="info.decision_id">
            {{ info.decision_id }}
          </dd>
        </dl>
        <h4>{{ $t('分支记录') }}</h4>
        <table>
          <thead><tr><th>{{ $t('分支名称') }}</th><th>{{ $t('分支键') }}</th><th>{{ $t('下一节点') }}</th><th>{{ $t('状态') }}</th></tr></thead>
          <tbody>
            <tr
              v-for="branch in spec.branches"
              :key="branch.key">
              <td>{{ branch.name }}</td><td>{{ branch.key }}</td><td>{{ target(branch.key) }}</td>
              <td
                v-if="info.selected_branch === branch.key"
                class="FINISHED">
                {{ $t('已选中') }}
              </td>
              <td v-else>
                {{ info.selected_branch ? $t('未选中') : '—' }}
              </td>
            </tr>
          </tbody>
        </table>
      </template>
      <dl v-else-if="tab === 1">
        <dt>{{ $t('决策智能体') }}</dt><dd>{{ $t('BKFlow 内置智能体') }}</dd>
        <dt>{{ $t('决策目标') }}</dt><dd>{{ spec.goal }}</dd>
        <dt>{{ $t('决策依据') }}</dt><dd>{{ spec.context.map(inputName).join('、') }}</dd>
      </dl>
      <dl v-else-if="tab === 2">
        <template v-for="(label, field) in fields">
          <dt
            :key="field"
            :title="field">
            {{ label }}
          </dt>
          <dd :key="field + '-value'">
            {{ outputValue(field) }}
          </dd>
        </template>
      </dl>
      <template v-else>
        <bk-radio-group
          v-if="info.route_version"
          v-model="logStage">
          <bk-radio value="analysis">
            {{ $t('AI 分析') }}
          </bk-radio>
          <bk-radio value="route">
            {{ $t('选择分支') }}
          </bk-radio>
        </bk-radio-group>
        <NodeLog
          v-if="logInfo.version"
          :key="logInfo.version"
          :execute-info="logInfo"
          :node-detail-config="nodeConfig" />
        <p v-else>
          {{ $t('未执行') }}
        </p>
      </template>
    </article>
  </div>
</template>
<script>
  import NodeLog from './ExecuteInfo/NodeLog.vue';

  export default {
    name: 'DecisionRecord',
    components: { NodeLog },
    props: {
      gate: { type: Object, required: true },
      pipeline: { type: Object, required: true },
      step: { type: Object, required: true },
      nodeConfig: { type: Object, required: true },
      phase: { type: String, required: true },
      busy: Boolean,
      canRetry: Boolean,
    },
    data() {
      return {
        tab: 0,
        logStage: 'analysis',
        fields: {
          selected_branch: this.$t('选中分支'),
          decision_status: this.$t('决策状态'),
          reason: this.$t('判断依据'),
          evidence: this.$t('参考信息'),
          decision_id: this.$t('决策编号'),
        },
        tabs: [this.$t('执行记录'), this.$t('输入参数'), this.$t('输出结果'), this.$t('节点日志')],
      };
    },
    computed: {
      spec() {
        return this.gate.ai_decision;
      },
      info() {
        return this.step.ai_decision || {};
      },
      logInfo() {
        return this.logStage === 'route' && this.info.route_version
          ? { state: this.info.route, version: this.info.route_version }
          : { state: this.info.analysis, version: this.step.version };
      },
      evidence() {
        return (this.info.evidence || []).map(key => this.pipeline.constants[`\${${key}}`]?.name || key);
      },
      stages() {
        return [
          { name: this.$t('AI 分析'), start: this.step.start_time, elapsed: this.info.analysis_elapsed, status: this.info.analysis },
          { name: this.$t('选择分支'), route: true, start: this.info.route_start_time, elapsed: this.info.route_elapsed, status: this.info.route },
        ];
      },
    },
    methods: {
      nameOf(key) {
        return this.spec.branches.find(b => b.key === key)?.name;
      },
      target(key) {
        const { conditions } = this.gate;
        const flow = Object.keys(conditions).find(id => conditions[id].decision_key === key);
        const id = this.pipeline.flows[flow]?.target;
        return this.pipeline.activities[id]?.name || this.pipeline.gateways[id]?.name || id;
      },
      inputName(key) {
        return this.pipeline.constants[key]?.name || key;
      },
      outputValue(field) {
        if (this.info.phase !== 'routed') return '—';
        if (field === 'evidence') return this.evidence.join('、') || '—';
        return this.info[field] || '—';
      },
      duration(seconds) {
        if (seconds === null || seconds === undefined || seconds === '') return '—';
        return [Number(Number(seconds).toFixed(2)), this.$tc('秒', 0)].join(' ');
      },
      showFailureLog() {
        this.logStage = this.info.route === 'FAILED' ? 'route' : 'analysis';
        this.tab = 3;
      },
      statusText(state, route) {
        return ({
          FAILED: route ? this.$t('选路失败') : this.$t('分析失败'),
          RUNNING: route ? this.$t('选路中') : this.$t('分析中'),
          FINISHED: route ? this.$t('选路成功') : this.$t('分析成功'),
          SUSPENDED: this.$t('已暂停'), REVOKED: this.$t('已撤销'),
        })[state] || this.$t('未执行');
      },
    },
  };
</script>
<style scoped lang="scss">
.decision-record {
  flex: 1; min-width: 0; overflow: auto; background: #f5f7fa; color: #63656e; font-size: 14px;
  header, nav, h4, .stages { display: flex; gap: 16px; align-items: center; color: #313238; }
  header { background: white; padding: 18px 20px; }
  .right { margin-left: auto; }
  article { margin: 16px; padding: 6px 20px 24px; background: white; }
  nav { margin-bottom: 18px; border-bottom: 1px solid #dcdee5; }
  nav button { border: 0; border-bottom: 2px solid transparent; height: 42px; padding: 0 8px; background: none; cursor: pointer; }
  nav .active { color: #3a84ff; border-color: #3a84ff; }
  h4 { margin: 24px 0 16px; padding-left: 10px; border-left: 3px solid #3a84ff; font-weight: 500; }
  .overview { display: flex; gap: 16px; padding: 16px 0; }
  .overview span { color: #979ba5; }
  .overview span + span { margin-left: 8%; }
  .stages { justify-content: space-around; padding: 16px; }
  .stages span::before { content: '●'; margin-right: 8px; }
  table { width: 100%; border-collapse: collapse; table-layout: fixed; text-align: left; }
  th { font-weight: 400; background: #f0f1f5; }
  th, td { padding: 10px 12px; border-bottom: 1px solid #eaebf0; overflow-wrap: anywhere; }
  th:nth-child(2) { width: 35%; }
  .FINISHED { color: #14a876; }
  .RUNNING { color: #3a84ff; }
  .FAILED { color: #ea3636; }
  dl { background: #f5f7fa; display: grid; grid-template-columns: 140px 1fr; gap: 16px; padding: 20px; }
  dt { color: #979ba5; }
  dd { margin: 0; overflow-wrap: anywhere; white-space: pre-line; }
}
</style>
