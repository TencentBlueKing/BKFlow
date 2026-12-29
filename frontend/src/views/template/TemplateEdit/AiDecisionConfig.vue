<template>
  <div>
    <bk-sideslider
      :is-show="!debugging"
      :width="864"
      :title="$t('配置节点')"
      :before-close="close">
      <div
        slot="content"
        class="decision-form">
        <div class="form-scroll">
          <header>
            <img
              src="@/assets/images/ai-decision.svg"
              width="32"
              height="32"
              alt="">
            <strong>{{ $t('AI 决策') }}</strong>
            <bk-button
              text
              class="right"
              @click="help = !help">
              {{ $t('查看使用说明') }}
            </bk-button>
          </header>
          <bk-alert
            v-if="help"
            type="info"
            :title="$t('确定后可在画布上快捷追加节点，或从连接点拖线。新连线按顺序填入未连接的分支。')" />
          <nav>
            <button
              :class="{ active: !outputs }"
              @click="outputs = false">
              {{ $t('节点配置') }}
            </button>
            <button
              :class="{ active: outputs }"
              @click="outputs = true">
              {{ $t('输出参数') }}
            </button>
          </nav>
          <template v-if="!outputs">
            <div class="two-fields">
              <div>
                <label>{{ $t('节点名称') }}<em>*</em></label>
                <bk-input
                  v-model.trim="draft.name"
                  :disabled="readonly"
                  :maxlength="50" />
              </div>
              <div>
                <label>{{ $t('决策智能体') }}<em>*</em></label>
                <div class="agent">
                  {{ $t('BKFlow 内置智能体') }}
                  <span
                    v-if="savedGateway && !available"
                    class="unavailable">{{ $t('未配置') }}</span>
                </div>
              </div>
            </div>
            <label>{{ $t('决策目标') }}<em>*</em></label>
            <bk-input
              v-model.trim="spec.goal"
              type="textarea"
              :rows="3"
              :maxlength="2000"
              :disabled="readonly"
              :placeholder="$t('描述需要判断的问题，以及作出决定时应考虑的信息')" />
            <label>{{ $t('决策依据') }}<em>*</em>
              <bk-button
                v-if="!readonly"
                class="right"
                text
                @click="selectInputs">{{ $t('选择变量') }}</bk-button>
            </label>
            <div class="chips">
              <button
                v-if="!spec.context.length"
                :disabled="readonly"
                @click="selectInputs">
                {{ $t('选择流程全局变量或上游节点输出') }}
              </button>
              <span
                v-for="key in spec.context"
                :key="key"
                :title="key">
                {{ displayName(key) }}
                <button
                  v-if="!readonly"
                  :aria-label="$t('删除')"
                  @click="spec.context.splice(spec.context.indexOf(key), 1)">×</button>
              </span>
            </div>
            <p class="tip">
              {{ $t('仅发送所选变量、目标和分支条件。敏感变量不可选。') }}
            </p>
            <h4>
              {{ $t('分支设置') }} <small>{{ $t('单选') }}</small>
              <bk-button
                v-if="!readonly"
                class="right"
                text
                :disabled="spec.branches.length >= 20"
                @click="add">
                ＋ {{ $t('添加分支') }}
              </bk-button>
            </h4>
            <table class="branches">
              <thead>
                <tr>
                  <th>{{ $t('分支名称') }}</th><th>{{ $t('判断条件') }}</th>
                  <th>{{ $t('下一节点') }}</th><th />
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="(branch, index) in spec.branches"
                  :key="branch.key">
                  <td>
                    <bk-input
                      v-model.trim="branch.name"
                      :disabled="readonly"
                      :maxlength="50"
                      :placeholder="$t('填写分支名称')" />
                  </td>
                  <td>
                    <bk-input
                      v-if="branch.key !== 'review'"
                      v-model.trim="branch.when"
                      type="textarea"
                      :rows="2"
                      :disabled="readonly"
                      :placeholder="$t('描述进入该分支的条件')"
                      :maxlength="1000" />
                    <span
                      v-else
                      class="tip">{{ $t('兜底分支，可改名。无匹配或证据不足时进入。') }}</span>
                  </td>
                  <td :class="{ linked: flow(branch.key) }">
                    {{ target(branch.key) }}
                  </td>
                  <td>
                    <span
                      v-if="branch.key === 'review'"
                      class="required">{{ $t('必选') }}</span>
                    <button
                      v-else-if="!readonly"
                      :aria-label="$t('删除')"
                      class="remove"
                      :title="removeTitle(branch.key)"
                      :disabled="!!flow(branch.key) || spec.branches.length <= 2"
                      @click="spec.branches.splice(index, 1)">
                      <i class="bk-icon icon-delete" />
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
            <bk-alert
              type="info"
              :title="allLinked
                ? $t('无匹配或证据不足时进入兜底分支。智能体超时或返回无效结果时，节点暂停，等待重新决策。')
                : $t('确定后可在画布上快捷追加节点，或从连接点拖线。新连线按顺序填入未连接的分支。')" />
          </template>
          <template v-else>
            <bk-alert
              type="info"
              :title="$t('下游节点可引用决策结果。修改输出变量名不会改变画布上的分支。')" />
            <h4>{{ $t('输出变量') }}</h4>
            <table>
              <thead><tr><th>{{ $t('输出项') }}</th><th>{{ $t('变量名') }}</th><th>{{ $t('示例值') }}</th></tr></thead>
              <tbody>
                <tr
                  v-for="item in outputRows"
                  :key="item.field">
                  <td>{{ item.title }}</td>
                  <td>
                    <bk-input
                      v-model.trim="aliases[item.field]"
                      :placeholder="item.field"
                      :disabled="readonly" />
                  </td>
                  <td>{{ item.example }}</td>
                </tr>
              </tbody>
            </table>
            <h4>{{ $t('分支与输出值') }}</h4>
            <table>
              <thead>
                <tr>
                  <th>{{ $t('分支名称') }}</th><th>{{ $t('选中分支') }}</th>
                  <th>{{ $t('决策状态') }}</th><th>{{ $t('下一节点') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="b in spec.branches"
                  :key="b.key">
                  <td>{{ b.name }}</td><td>{{ b.key }}</td><td>{{ b.key === 'review' ? 'abstained' : 'selected' }}</td>
                  <td>{{ target(b.key) }}</td>
                </tr>
              </tbody>
            </table>
            <p class="tip">
              {{ $t('无匹配或证据不足时进入兜底分支。请求失败时，流程在当前节点暂停。') }}
            </p>
          </template>
        </div>
        <footer>
          <bk-button
            v-if="!readonly"
            theme="primary"
            @click="save">
            {{ $t('确定') }}
          </bk-button>
          <bk-button @click="close">
            {{ readonly ? $t('关闭') : $t('取消') }}
          </bk-button>
          <bk-button
            v-if="!readonly && templateId"
            class="right"
            @click="openDebug">
            {{ $t('单步调试') }}
          </bk-button>
        </footer>
      </div>
    </bk-sideslider>
    <bk-dialog
      v-model="picking"
      :title="$t('选择决策依据')"
      :width="680"
      :mask-close="false"
      @confirm="spec.context = picked.slice()">
      <div class="input-picker">
        <bk-input
          v-model="keyword"
          :placeholder="$t('搜索变量名称或变量键')"
          clearable />
        <div class="choices">
          <table>
            <thead><tr><th>{{ $t('变量') }}</th><th>{{ $t('来源') }}</th><th>{{ $t('类型') }}</th></tr></thead>
            <tbody>
              <tr v-if="!choices.length">
                <td colspan="3">
                  {{ $t('暂无数据') }}
                </td>
              </tr>
              <tr
                v-for="key in choices"
                :key="key">
                <td>
                  <label><input
                           v-model="picked"
                           type="checkbox"
                           :disabled="!inputs.includes(key) || (picked.length >= 32 && !picked.includes(key))"
                           :value="key">
                    {{ displayName(key) }} <code>{{ key }}</code></label>
                </td>
                <td>{{ source(key) }}</td>
                <td>{{ inputs.includes(key) ? constants[key].custom_type || $t('字符串') : $t('敏感 · 不可选') }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        {{ $t('已选') }} {{ picked.length }} / 32
      </div>
    </bk-dialog>
    <decision-debug
      v-if="debugging"
      :gateway="draft"
      :constants="constants"
      :targets="targets"
      :available="available"
      :space-id="spaceId"
      :template-id="templateId"
      @close="debugging = false" />
  </div>
</template>
<script>
  import DecisionDebug from './DecisionDebug.vue';

  const fields = ['selected_branch', 'decision_status', 'reason', 'evidence', 'decision_id'];
  export default {
    name: 'AiDecisionConfig',
    components: { DecisionDebug },
    props: {
      gateway: { type: Object, required: true },
      constants: { type: Object, required: true },
      lines: { type: Array, required: true },
      locations: { type: Array, required: true },
      templateId: { type: [String, Number], default: undefined },
      spaceId: { type: [String, Number], required: true },
      readonly: Boolean,
      available: Boolean,
      savedGateway: { type: Object, default: undefined },
    },
    data() {
      const draft = JSON.parse(JSON.stringify(this.gateway));
      const aliases = {};
      Object.entries(this.constants).forEach(([key, variable]) => {
        const field = variable.source_info?.[draft.id]?.[0];
        if (fields.includes(field)) aliases[field] = key.slice(2, -1);
      });
      return { draft, spec: draft.ai_decision, aliases, outputs: false, debugging: false, picking: false, picked: [], keyword: '', help: false };
    },
    computed: {
      targets() {
        return Object.fromEntries(this.spec.branches.map(b => [b.key, this.target(b.key)]));
      },
      allLinked() {
        return this.spec.branches.every(b => this.flow(b.key));
      },
      outputRows() {
        const labels = [this.$t('选中分支'), this.$t('决策状态'), this.$t('判断依据'), this.$t('参考信息'), this.$t('决策编号')];
        const examples = [this.spec.branches[0].key, 'selected', this.$t('缺失字段与变更一致'), this.spec.context.map(this.displayName).join('、') || '—', 'dec_20261217_0328'];
        return fields.map((field, index) => ({ field, title: labels[index], example: examples[index] }));
      },
      choices() {
        return this.upstreamKeys.filter(key => (this.displayName(key) + key).toLowerCase().includes(this.keyword.toLowerCase()));
      },
      inputs() {
        return this.upstreamKeys.filter((key) => {
          const v = this.constants[key];
          return !v.is_sensitive && !v.sensitive && !v.is_secret
            && !/password|secret|token|credential|private_key|密码|密钥|凭证/i.test(key + v.name + v.custom_type + JSON.stringify(v.source_info || {}));
        });
      },
      upstreamKeys() {
        const upstream = new Set();
        const visit = (id) => {
          this.lines.filter(line => line.target.id === id).forEach(({ source }) => {
            if (upstream.has(source.id)) return;
            upstream.add(source.id);
            visit(source.id);
          });
        };
        visit(this.draft.id);
        return Object.keys(this.constants).filter((key) => {
          const v = this.constants[key];
          return v.source_type !== 'component_outputs'
            || Object.keys(v.source_info || {}).every(id => upstream.has(id) && id !== this.draft.id);
        });
      },
    },
    methods: {
      displayName(key) {
        return this.constants[key]?.name || key;
      },
      source(key) {
        const variable = this.constants[key];
        if (variable.source_type !== 'component_outputs') return this.$t('全局变量');
        const ids = Object.keys(variable.source_info || {});
        return this.locations.filter(n => ids.includes(n.id)).map(n => n.name)
          .join('、');
      },
      selectInputs() {
        this.picked = this.spec.context.filter(key => this.inputs.includes(key));
        this.keyword = '';
        this.picking = true;
      },
      openDebug() {
        if (!this.savedGateway || !this.allLinked || !this.spec.context.length
          || this.spec.context.some(key => !this.inputs.includes(key))
          || JSON.stringify(this.spec) !== JSON.stringify(this.savedGateway.ai_decision)
          || JSON.stringify(this.draft.outgoing) !== JSON.stringify(this.savedGateway.outgoing)) {
          this.warn(this.$t('请先保存流程再调试'));
          return;
        }
        this.debugging = true;
      },
      close() {
        this.$emit('close');
      },
      flow(key) {
        return Object.keys(this.draft.conditions).find(id => this.draft.conditions[id].decision_key === key);
      },
      target(key) {
        const line = this.lines.find(l => l.id === this.flow(key));
        return line ? this.locations.find(n => n.id === line.target.id)?.name || this.$t('已连接') : this.$t('未连接');
      },
      removeTitle(key) {
        if (this.flow(key)) return this.$t('请先在画布断开连线');
        return this.spec.branches.length <= 2 ? this.$t('至少保留一个业务分支') : this.$t('删除');
      },
      add() {
        this.spec.branches.splice(-1, 0, { key: `b_${Date.now()}`, name: '', when: '' });
      },
      warn(message) {
        this.$bkMessage({ theme: 'warning', message });
      },
      save() {
        if (this.readonly) return;
        const { id, conditions } = this.draft;
        const { branches, goal, context } = this.spec;
        if (!this.draft.name || !goal || !context.length || context.some(key => !this.inputs.includes(key))
          || branches.some(b => !b.name || (b.key !== 'review' && !b.when))
          || new Set(branches.map(b => b.name)).size !== branches.length) {
          this.warn(this.$t('请填写目标、依据和分支条件，分支名不能重复'));
          return;
        }
        branches.forEach((b) => {
          const flow = this.flow(b.key);
          if (flow) conditions[flow].name = b.name;
        });
        const constants = { ...this.constants };
        Object.keys(constants).forEach((key) => {
          if (constants[key].source_info?.[id]?.length) delete constants[key];
        });
        for (const field of fields) {
          const name = this.aliases[field];
          if (!name) continue;
          const key = `\${${name}}`;
          if (!/^[a-zA-Z_]\w{0,49}$/.test(name) || constants[key]) {
            this.warn(this.$t('变量名重复或格式不合法'));
            return;
          }
          constants[key] = {
            index: Object.keys(constants).length,
            ...this.constants[key],
            key, name, source_type: 'component_outputs', source_info: { [id]: [field] },
            source_tag: `ai_decision.${field}`, value: '', show_type: 'hide', custom_type: '',
          };
        }
        this.$emit('save', this.draft, constants);
      },
    },
  };
</script>
<style scoped lang="scss">
.decision-form, .input-picker {
  color: #63656e;
  font-size: 14px;
  button:not(.bk-button) { padding: 0; border: 0; background: none; cursor: pointer; color: inherit; }
  button:disabled { cursor: not-allowed; }
  table { border-collapse: collapse; width: 100%; margin-bottom: 20px; table-layout: fixed; text-align: left; }
  th { color: #63656e; font-weight: 400; background: #f0f1f5; }
  th, td { padding: 10px 14px; overflow-wrap: anywhere; }
  td { padding-top: 12px; padding-bottom: 12px; border-bottom: 1px solid #eaebf0; }
  .linked { color: #3a84ff; }
  .tip { color: #979ba5; font-size: 13px; line-height: 20px; }
}
.input-picker {
  .choices { max-height: 45vh; overflow: auto; margin: 16px 0; }
  th:first-child { width: 46%; }
  code { color: #979ba5; font-size: 12px; }
}
.decision-form {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 60px);
  .form-scroll { padding: 20px 34px; overflow-y: auto; flex: 1; }
  header, label, footer, h4 { display: flex; align-items: center; gap: 10px; color: #313238; }
  header { font-size: 16px; margin-bottom: 10px; }
  .right { margin-left: auto; }
  .right.bk-button-text { color: #3a84ff; }
  ::v-deep .bk-limit-box { display: none; }
  ::v-deep .bk-form-textarea.textarea-maxlength { padding: 6px 10px; }
  nav {
    display: flex; gap: 12px; border-bottom: 1px solid #dcdee5; margin-bottom: 20px;
    button:not(.bk-button) { height: 42px; padding: 0 14px; border-bottom: 2px solid transparent; }
    button.active:not(.bk-button) { border-bottom-color: #3a84ff; color: #3a84ff; }
  }
  label { margin: 18px 0 8px; gap: 4px; }
  em { color: #ea3636; }
  .two-fields { display: grid; grid-template-columns: 39% 1fr; gap: 20px; label { margin-top: 0; } }
  .agent, .chips { display: flex; gap: 8px; align-items: center; padding: 5px 10px; min-height: 32px; border: 1px solid #c4c6cc; border-radius: 2px; }
  .agent { background: #fafbfd; color: #313238; }
  .unavailable { color: #b34700; margin-left: auto; font-size: 12px; }
  .chips {
    flex-wrap: wrap; min-height: 40px; color: #979ba5;
    span { padding: 3px 9px; color: #313238; background: #f0f1f5; border-radius: 2px; overflow-wrap: anywhere; }
  }
  .tip { margin-top: 8px; }
  h4 { margin: 24px 0 12px; font-size: 15px; font-weight: 500; }
  h4::before { content: ''; height: 16px; width: 3px; background: #3a84ff; }
  small, .required { font-size: 12px; border-radius: 2px; padding: 3px 10px; }
  small { color: #3a84ff; background: #e1ecff; }
  .required { background: #f5f7fa; white-space: nowrap; }
  .branches {
    ::v-deep .bk-form-textarea { min-height: 54px; height: 54px; }
    td { padding-top: 9px; padding-bottom: 9px; }
    th:first-child { width: 23%; }
    th:nth-child(3) { width: 17%; }
    th:last-child { width: 76px; }
    td:last-child { text-align: center; }
    .remove { font-size: 16px; color: #63656e; &:disabled { color: #c4c6cc; } }
  }
  footer { border-top: 1px solid #dcdee5; padding: 14px 34px; .bk-button { min-width: 90px; } }
}
</style>
