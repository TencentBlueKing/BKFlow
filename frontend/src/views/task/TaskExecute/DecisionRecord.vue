<template>
  <div class="decision-record">
    <header>
      <DecisionIcon
        class="decision-symbol"
        aria-hidden="true" />
      <strong>{{ gate.name || $t('AI 决策') }}</strong>
      <span v-if="info.is_mock">{{ $t('模拟决策') }}</span>
      <span
        class="phase"
        :class="step.state">{{ displayPhase }}</span>
      <bk-button
        v-if="canForce"
        class="right"
        theme="danger"
        outline
        :loading="busy"
        @click="$emit('force')">
        {{ $t('强制失败') }}
      </bk-button>
      <bk-button
        v-else-if="canRetry && info.action"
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
        <div
          v-if="info.error"
          class="failure">
          <bk-alert
            type="warning"
            :title="failureReason(info)" />
          <bk-button
            text
            @click="showFailureLog">
            {{ $t('查看日志') }}
          </bk-button>
        </div>
        <div
          v-if="info.failure_type === 'forced'"
          class="force-meta">
          {{ $t('操作时间') }} · {{ fullTime(info.forced_at) }}
          <span>{{ $t('操作人') }} · {{ info.operator || $t('未记录') }}</span>
        </div>
        <dl
          class="result"
          :class="{ routed: info.phase === 'routed' }">
          <dt>{{ $t('实际路由') }}</dt>
          <dd
            :class="{ matched: selectedBranch }"
            v-text="selectedBranch || $t('尚未选中')" />
          <dd class="elapsed">
            {{ $t('节点总耗时') }} {{ duration(step.elapsed_time) }}
            <div v-if="info.attempt_elapsed != null">
              {{ $t('分析耗时') }} {{ duration(info.attempt_elapsed) }}
            </div>
          </dd>
          <template v-if="!info.is_mock && (info.reason || info.phase === 'analyzing')">
            <dt>{{ $t('判断依据') }}</dt>
            <dd>{{ info.reason || $t('等待智能体返回结果') }}</dd>
          </template>
          <template v-if="!info.is_mock && info.proposed_branch && info.proposed_branch !== info.selected_branch">
            <dt>{{ $t('分析建议') }}</dt>
            <dd>{{ nameOf(info.proposed_branch) }}</dd>
          </template>
        </dl>
        <DecisionProcess
          v-if="!info.is_mock"
          :decision="info"
          :spec="spec"
          :constants="pipeline.constants" />
        <section
          v-if="!info.is_mock && attempts.length > 1"
          class="history">
          <h4>
            {{ $t('决策历史') }}
            <span>{{ $t('共 {n} 次', { n: attempts.length }) }}</span>
          </h4>
          <details
            v-for="(item, i) in attempts"
            :key="attempts.length - i">
            <summary>
              <span class="round">
                {{ $t('第 {n} 次', { n: attempts.length - i }) }}
                <small v-if="!i">{{ $t('本次') }}</small>
              </span>
              <time :title="item.started_at">{{ startTime(item.started_at) }}</time>
              <span>{{ $t('分析耗时') }} {{ duration(item.elapsed) }}</span>
              <span :class="item.status">{{ attemptLabel(item) }}</span>
              <span class="suggestion">
                {{ item.selected_branch ? nameOf(item.selected_branch) : $t('未选路') }}
              </span>
            </summary>
            <div class="detail">
              <span>{{ $t('开始时间') }} · {{ fullTime(item.started_at) }}</span>
              <template v-if="item.status === 'failed'">
                <span class="failed">{{ $t('失败原因') }} · {{ failureReason(item) }}</span>
                <template v-if="item.failure_type === 'forced'">
                  <span>{{ $t('操作时间') }} · {{ fullTime(item.finished_at) }}</span>
                  <span>{{ $t('操作人') }} · {{ item.operator || $t('未记录') }}</span>
                </template>
                <span v-else>{{ $t('结束时间') }} · {{ fullTime(item.finished_at) }}</span>
              </template>
              <template v-else-if="item.status === 'finished'">
                <span v-if="item.decision_id">{{ $t('决策编号') }} · {{ item.decision_id }}</span>
                <span>{{ $t('判断依据') }} · {{ item.reason || '—' }}</span>
                <DecisionProcess
                  compact
                  :decision="item"
                  :spec="spec"
                  :constants="pipeline.constants" />
              </template>
              <span v-else>{{ $t('等待智能体返回结果') }}</span>
            </div>
          </details>
        </section>
        <details class="stages">
          <summary>{{ $t('阶段详情') }}</summary>
          <table>
            <thead><tr><th>{{ $t('阶段') }}</th><th>{{ $t('开始时间') }}</th><th>{{ $t('耗时') }}</th><th>{{ $t('状态') }}</th></tr></thead>
            <tbody>
              <tr
                v-for="row in stages"
                :key="row.name">
                <td>{{ row.name }}</td><td>{{ row.start || '—' }}</td>
                <td>{{ duration(row.elapsed) }}</td>
                <td :class="row.status">
                  {{ row.status ? statusText(row.status, row.route) : '—' }}
                </td>
              </tr>
            </tbody>
          </table>
        </details>
      </template>
      <dl v-else-if="tab === 1">
        <dt>{{ $t('决策智能体') }}</dt><dd>{{ info.is_mock ? $t('模拟决策') : $t('BKFlow 内置智能体') }}</dd>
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
          <dd
            :key="field + '-value'"
            v-text="outputValue(field)" />
        </template>
      </dl>
      <template v-else>
        <bk-radio-group
          v-if="info.route_version"
          v-model="logStage">
          <bk-radio value="analysis">
            {{ info.is_mock ? $t('模拟决策') : $t('AI 分析') }}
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
  import DecisionProcess from '@/components/DecisionProcess.vue';
  import DecisionIcon from '@/components/canvas/ProcessCanvas/components/DecisionIcon.vue';
  import NodeLog from './ExecuteInfo/NodeLog.vue';

  export default {
    name: 'DecisionRecord',
    components: { DecisionIcon, DecisionProcess, NodeLog },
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
      canForce() {
        return this.canRetry && !this.info.is_mock && this.info.phase === 'analyzing' && !!this.info.force_version;
      },
      attempts() {
        return [...(this.info.history || [])].reverse();
      },
      displayPhase() {
        if (this.info.phase === 'analysis_failed' && this.info.failure_type) {
          return this.attemptLabel({ status: 'failed', failure_type: this.info.failure_type });
        }
        if (this.info.is_mock && ['analyzing', 'analysis_failed'].includes(this.info.phase)) {
          return this.statusText(this.info.analysis, false);
        }
        return this.phase;
      },
      selectedBranch() {
        const key = this.info.selected_branch;
        if (!key) return '';
        const name = this.nameOf(key);
        const next = this.target(key);
        return next ? `${name} → ${next}` : name;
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
          {
            name: this.info.is_mock ? this.$t('模拟决策') : this.$t('AI 分析'),
            start: this.info.attempt_started_at ? this.fullTime(this.info.attempt_started_at) : this.step.start_time,
            elapsed: this.info.attempt_elapsed ?? this.info.analysis_elapsed,
            status: ({ finished: 'FINISHED', failed: 'FAILED' })[this.info.attempt_status] || this.info.analysis,
          },
          ...(this.info.wait_elapsed >= 0.005 ? [{
            name: this.$t('引擎等待'),
            elapsed: this.info.wait_elapsed,
            status: this.info.phase === 'syncing' ? 'syncing' : '',
          }] : []),
          { name: this.$t('选择分支'), route: true, start: this.info.route_start_time, elapsed: this.info.route_elapsed, status: this.info.route },
        ];
      },
    },
    methods: {
      failureReason(item) {
        if (item.failure_type === 'forced') return this.$t('分析被强制中止，本轮未选路');
        return item.error || this.attemptLabel(item);
      },
      attemptLabel(item) {
        const failures = {
          forced: this.$t('强制失败'),
          timeout: this.$t('分析超时'),
          invalid_response: this.$t('响应解析失败'),
          interrupted: this.$t('本轮已失效'),
          model: this.$t('模型调用失败'),
        };
        if (item.status === 'failed') return failures[item.failure_type] || this.$t('分析失败');
        return ({
          finished: this.$t('分析成功'),
          running: this.$t('分析中'),
          pending: this.$t('等待分析'),
        })[item.status] || '—';
      },
      fullTime(value) {
        return value ? new Date(value).toLocaleString() : '—';
      },
      startTime(value) {
        if (!value) return '—';
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return '—';
        return date.toLocaleTimeString('en-GB', { hour12: false });
      },
      nameOf(key) {
        return this.spec.branches.find(b => b.key === key)?.name || key;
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
        if (this.info.is_mock && ['reason', 'evidence'].includes(field)) return '—';
        if (this.info.phase !== 'routed') return '—';
        if (field === 'evidence') return this.evidence.join('、') || '—';
        return this.info[field] || '—';
      },
      duration(seconds) {
        if (seconds === null || seconds === undefined || seconds === '') return '—';
        return [Number(seconds).toFixed(2), this.$tc('秒', 0)].join(' ');
      },
      showFailureLog() {
        this.logStage = this.info.route === 'FAILED' ? 'route' : 'analysis';
        this.tab = 3;
      },
      statusText(state, route) {
        if (this.info.is_mock && !route) {
          const mockStatus = { FAILED: this.$t('失败'), RUNNING: this.$t('执行中'), FINISHED: this.$t('完成') };
          if (mockStatus[state]) return mockStatus[state];
        }
        return ({
          syncing: this.$t('正在同步决策结果'),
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
  flex: 1; min-width: 0; overflow: auto; background: white; color: #63656e; font-size: 14px;
  header, nav { display: flex; gap: 16px; align-items: center; color: #313238; }
  header { background: white; padding: 18px 20px; }
  .decision-symbol { flex: none; width: 22px; height: 22px; color: #3a84ff; }
  header strong { overflow-wrap: anywhere; }
  header span, .right { flex: none; }
  .phase { margin-left: auto; }
  article { padding: 0 24px 24px; }
  nav { margin-bottom: 18px; border-bottom: 1px solid #dcdee5; }
  nav button { border: 0; border-bottom: 2px solid transparent; height: 42px; padding: 0 8px; background: none; cursor: pointer; }
  nav .active { color: #3a84ff; border-color: #3a84ff; }
  .failure { display: grid; grid-template-columns: 1fr auto; gap: 12px; align-items: center; }
  .force-meta { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 8px; }
  .result {
    margin: 16px 0 24px; line-height: 22px; grid-template-columns: 80px minmax(0, 1fr) auto;
    border-radius: 4px;
    &.routed { background: #effaf6; }
    &.routed dt { color: #00875a; }
    dd:nth-child(n+4) { grid-column: 2 / 4; }
    dd:nth-child(2) { grid-column: 2; }
    .elapsed { grid-column: 3; white-space: nowrap; }
  }
  .history {
    h4 { margin: 24px 0 14px; padding-left: 10px; border-left: 3px solid #3a84ff; font-size: 15px; color: #313238; }
    h4 span { float: right; color: #63656e; font-size: 14px; font-weight: 400; }
    details { margin-bottom: 6px; background: #f5f7fa; }
    summary {
      display: grid; grid-template-columns: 12px 1.3fr 1fr 1.6fr 1.2fr 1fr; gap: 8px; align-items: center;
      padding: 12px; cursor: pointer; overflow-wrap: anywhere;
    }
    summary::before { content: ''; width: 6px; height: 6px; border: solid #63656e; border-width: 1px 1px 0 0; transform: rotate(45deg); }
    details[open] summary::before { transform: rotate(135deg); }
    .detail { padding: 4px 16px 14px; overflow-wrap: anywhere; }
    .detail > span { display: block; line-height: 24px; }
    .round { color: #313238; }
    small, .running { color: #3a84ff; }
    .finished { color: #00875a; }
    .failed { color: #c42929; }
    .suggestion { text-align: right; }
  }
  .stages summary { padding: 12px 0; cursor: pointer; color: #63656e; }
  .matched { color: #313238; font-size: 16px; font-weight: 600; }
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
