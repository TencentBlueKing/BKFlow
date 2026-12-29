<template>
  <section class="decision-debug">
    <header>
      <DecisionIcon
        class="decision-symbol"
        aria-hidden="true" />
      <strong>{{ gateway.name }}</strong>
      <span>{{ $t('BKFlow 内置智能体') }}</span>
      <bk-button
        class="right"
        :disabled="loading"
        @click="reset">
        {{ $t('重置输入') }}
      </bk-button>
      <bk-button
        theme="primary"
        :loading="loading"
        :disabled="comparing || (real ? !available : !branchKey)"
        @click="run">
        {{ real && result ? $t('重新决策') : $t('执行单步') }}
      </bk-button>
      <button
        :disabled="loading"
        :aria-label="$t('关闭')"
        @click="$emit('close')">
        ×
      </button>
    </header>
    <div class="body">
      <aside>
        <h4>{{ $t('调试方式') }}</h4>
        <bk-radio-group
          v-model="mode"
          :disabled="loading"
          @change="clearResult">
          <bk-radio value="mock">
            {{ $t('模拟决策') }}
          </bk-radio>
          <bk-radio value="real">
            {{ $t('真实决策') }}
          </bk-radio>
        </bk-radio-group>
        <template v-if="real">
          <label>{{ $t('决策目标') }}</label>
          <p>{{ spec.goal }}</p>
          <bk-alert
            :type="available ? 'info' : 'warning'"
            :title="available
              ? $t('执行单步将调用 BKFlow 智能体，仅预演分支，不执行下游节点。')
              : $t('平台尚未配置 AI 决策，请联系管理员。')" />
          <bk-button
            v-if="!available"
            text
            @click="mode = 'mock'; clearResult()">
            {{ $t('切换到模拟决策') }}
          </bk-button>
        </template>
        <template v-else>
          <label>{{ $t('命中分支') }}</label>
          <bk-select
            v-model="branchKey"
            :disabled="loading"
            :placeholder="$t('请选择执行分支')"
            @change="clearResult">
            <bk-option
              v-for="b in spec.branches"
              :id="b.key"
              :key="b.key"
              :name="b.name + ' → ' + targets[b.key]" />
          </bk-select>
          <bk-alert
            type="info"
            :title="$t('模拟决策不会调用 BKFlow 智能体，也不会执行下游节点。')" />
        </template>
        <bk-alert
          v-if="error"
          type="error"
          :title="error" />
        <section
          v-if="history.length"
          class="history">
          <h4>
            {{ $t('调试记录') }}
            <bk-button
              class="right"
              text
              :disabled="loading || history.length < 2"
              @click="comparing = !comparing">
              {{ comparing ? $t('返回调试') : $t('对比结果') }}
            </bk-button>
          </h4>
          <div
            v-for="round in history"
            :key="round.id"
            class="round">
            <button
              type="button"
              class="round-link"
              :disabled="loading"
              @click="inspect(round)">
              {{ $t('第 {n} 次', { n: round.id }) }} · {{ round.mode === 'real' ? $t('真实决策') : $t('模拟决策') }}
            </button>
            <span
              :class="round.error ? 'failed' : 'success'"
              :title="round.error || round.name">
              {{ round.error ? $t('调试失败') : round.name }}
            </span>
            <small>{{ round.duration }} ms</small>
            <bk-button
              text
              :disabled="loading"
              @click="restore(round)">
              {{ $t('恢复输入') }}
            </bk-button>
          </div>
        </section>
      </aside>
      <main v-if="comparing">
        <DecisionDebugCompare
          :history="history"
          :spec="spec"
          :constants="constants" />
      </main>
      <main v-else-if="real && !result">
        <h4>
          {{ $t('本次输入') }}
          <bk-button
            text
            class="right"
            :disabled="loading"
            @click="editing = !editing">
            {{ editing ? $t('完成') : $t('编辑输入') }}
          </bk-button>
        </h4>
        <table>
          <thead><tr><th>{{ $t('变量') }}</th><th>{{ $t('将发送的内容') }}</th></tr></thead>
          <tbody>
            <tr
              v-for="key in spec.context"
              :key="key">
              <td :title="key">
                {{ constants[key].name || key }}
              </td>
              <td>
                <bk-input
                  v-if="editing"
                  v-model="samples[key]"
                  :disabled="loading"
                  :placeholder="$t('输入本次调试值')" />
                <span v-else>{{ samples[key] || '—' }}</span>
              </td>
            </tr>
          </tbody>
        </table>
        <p>{{ $t('本次调试使用独立会话，修改输入仅对本次调试生效。') }}</p>
      </main>
      <main v-else>
        <h4>
          {{ real ? $t('分支预演') : $t('模拟结果') }}
          <span
            v-if="result"
            class="success">{{ $t('调试成功') }}</span>
          <bk-button
            v-if="real"
            text
            class="right"
            @click="clearResult">
            {{ $t('编辑输入') }}
          </bk-button>
        </h4>
        <div
          v-if="matched"
          class="path-preview">
          <DecisionIcon
            class="decision-symbol"
            aria-hidden="true" />
          {{ gateway.name }}<span>{{ matched.name }}</span> → {{ targets[matched.key] }}
          <small class="right">{{ $t('预计进入') }}</small>
        </div>
        <template v-if="real && result && !result.is_mock">
          <p v-if="result.reason">
            {{ $t('判断依据') }} · {{ result.reason }}
          </p>
          <DecisionProcess
            :decision="result"
            :spec="spec"
            :constants="constants"
            :targets="targets" />
        </template>
        <table v-else>
          <thead>
            <tr>
              <th>{{ $t('分支名称') }}</th>
              <th>{{ $t('下一节点') }}</th><th>{{ $t('判断结果') }}</th>
              <th>
                {{ $t('来源') }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="b in spec.branches"
              :key="b.key">
              <td>{{ b.name }}</td><td>{{ targets[b.key] }}</td>
              <td :class="{ success: matched === b }">
                <span v-if="!matched">—</span>
                <span v-else-if="matched === b">{{ $t('命中') }}</span>
                <span v-else>{{ b.key === 'review' ? $t('未使用') : $t('未命中') }}</span>
              </td>
              <td>
                {{ $t('模拟') }}
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="real && result">
          {{ $t('重新决策将使用独立会话，再次调用 BKFlow 智能体。') }}
        </p>
      </main>
    </div>
  </section>
</template>
<script>
  import DecisionIcon from '@/components/canvas/ProcessCanvas/components/DecisionIcon.vue';
  import DecisionProcess from '@/components/DecisionProcess.vue';
  import DecisionDebugCompare from './DecisionDebugCompare.vue';
  import axios from 'axios';

  export default {
    name: 'DecisionDebug',
    components: { DecisionIcon, DecisionProcess, DecisionDebugCompare },
    props: {
      gateway: { type: Object, required: true },
      constants: { type: Object, required: true },
      targets: { type: Object, required: true },
      templateId: { type: [String, Number], required: true },
      spaceId: { type: [String, Number], required: true },
      available: Boolean,
    },
    data() {
      return {
        mode: 'real', branchKey: '', samples: {}, result: null, error: '', loading: false, editing: false,
        history: [], comparing: false,
      };
    },
    computed: {
      scope() {
        return JSON.stringify([this.spaceId, this.templateId, this.gateway.id]);
      },
      spec() {
        return this.gateway.ai_decision;
      },
      real() {
        return this.mode === 'real';
      },
      matched() {
        return this.spec.branches.find(b => b.key === (this.result || {}).selected_branch);
      },
    },
    watch: {
      scope: {
        immediate: true,
        handler() {
          this.history = [];
          this.loading = false;
          this.mode = 'real';
          this.reset();
        },
      },
    },
    beforeDestroy() {
      this.history = [];
    },
    methods: {
      inspect(round) {
        this.restore(round);
        this.editing = false;
        this.result = round.result;
        this.error = round.error;
      },
      restore(round) {
        this.clearResult();
        this.mode = round.mode;
        this.branchKey = round.branchKey;
        this.editing = this.real;
        if (this.real) this.samples = { ...round.inputs };
      },
      clearResult() {
        this.comparing = false;
        this.result = null;
        this.error = '';
      },
      reset() {
        this.clearResult();
        this.branchKey = '';
        this.editing = false;
        this.samples = {};
        this.spec.context.forEach((key) => {
          const v = this.constants[key];
          const value = v.source_type === 'custom' ? v.value : '';
          this.$set(this.samples, key, typeof value === 'string' ? value : JSON.stringify(value ?? ''));
        });
      },
      async run() {
        if (this.loading || (this.real ? !this.available : !this.branchKey)) return;
        this.clearResult();
        if (this.real && this.spec.context.some(key => !this.samples[key]?.trim())) {
          this.editing = true;
          this.error = this.$t('请填写调试值');
          return;
        }
        this.loading = true;
        const { history, mode, scope } = this;
        const inputs = this.real ? { ...this.samples } : {};
        const branchKey = this.real ? '' : this.branchKey;
        const started = performance.now();
        const current = () => history === this.history && scope === this.scope;
        try {
          const { data } = await axios.post('api/template/debug/step_run/', {
            space_id: this.spaceId, template_id: this.templateId, node_id: this.gateway.id, mode: this.mode,
            input_overrides: inputs,
            mock_outputs: this.real ? {} : { selected_branch: branchKey },
          }, { timeout: 75000, businessErrorFormatter: () => null });
          if (!current()) return;
          const output = data.data || {};
          const decision = output.decision || {};
          const preview = output.preview_flow_ids || [];
          const hit = this.gateway.conditions[preview[0]];
          if (data.result && output.status === 'finished' && preview.length === 1 && hit
            && (!output.node_id || output.node_id === this.gateway.id)
            && (decision.is_mock === undefined || decision.is_mock === (mode === 'mock'))
            && decision.selected_branch && hit.decision_key === decision.selected_branch) {
            this.result = decision;
          } else {
            this.error = output.error_detail?.message || data.message || this.$t('调试失败');
          }
        } catch {
          if (current()) this.error = this.$t('调试失败');
        } finally {
          if (current()) {
            this.loading = false;
            history.unshift({
              id: (history[0]?.id || 0) + 1,
              mode,
              inputs,
              branchKey,
              duration: Math.round(performance.now() - started),
              result: this.result,
              error: this.error,
              name: this.matched?.name || (this.result || {}).selected_branch,
            });
            if (history.length > 10) history.pop();
          }
        }
      },
    },
  };
</script>
<style scoped lang="scss">
.decision-debug {
  position: fixed;
  bottom: 0;
  left: 240px;
  right: 0;
  background: #fff;
  height: min(540px, 65vh);
  box-shadow: 0 -4px 15px #25324a1a;
  z-index: 1010;
  color: #63656e;
  font-size: 14px;
  .decision-symbol { flex: none; width: 18px; height: 18px; color: #3a84ff; }
  header, h4, .path-preview { display: flex; gap: 12px; align-items: center; color: #313238; }
  header { height: 60px; padding: 0 24px; border-bottom: 1px solid #dcdee5; }
  header span, p { font-size: 13px; color: #979ba5; }
  header button:not(.bk-button) { border: none; background: transparent; font-size: 24px; color: #979ba5; cursor: pointer; }
  .right { margin-left: auto; }
  .body { display: grid; grid-template-columns: 40% 60%; height: calc(100% - 60px); }
  aside, main { min-width: 0; padding: 22px 28px; overflow: auto; overflow-wrap: anywhere; }
  aside { border-right: 1px solid #dcdee5; }
  h4 { font-weight: 500; margin: 0 0 18px; }
  h4::before { content: ''; width: 3px; height: 16px; background: #3a84ff; }
  label { display: block; margin: 22px 0 10px; }
  .bk-form-radio { display: inline-flex; margin: 0 30px 0 0; }
  p { line-height: 22px; margin: 10px 0; white-space: pre-line; }
  aside p { color: #63656e; }
  .bk-alert { margin: 22px 0 10px; }
  table { width: 100%; border-collapse: collapse; table-layout: fixed; text-align: left; }
  th { font-weight: 400; background: #f0f1f5; }
  th, td { padding: 10px 12px; border-bottom: 1px solid #eaebf0; }
  .history { border-top: 1px solid #dcdee5; padding-top: 14px; margin-top: 18px; }
  .history h4 { margin-bottom: 6px; }
  .round { display: grid; grid-template-columns: auto minmax(40px, 1fr) auto auto; gap: 8px; align-items: center; font-size: 12px; }
  .round-link { border: 0; padding: 0; color: #1763c5; font: inherit; background: transparent; cursor: pointer; }
  .round-link:hover { text-decoration: underline; }
  .round span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .round small { color: #63656e; font-size: inherit; }
  .failed { color: #c42929; }
  .success { color: #14a876; }
  .path-preview { margin-bottom: 12px; padding: 16px; background: #f5f7fa; }
  .path-preview span, small { color: #3a84ff; }
}
@media (max-width: 1040px) { .decision-debug { left: 0; } }
</style>
