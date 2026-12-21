<template>
  <bk-sideslider
    :is-show="true"
    :width="640"
    :title="$t('AI 决策')"
    :before-close="close">
    <div
      slot="content"
      class="decision-form">
      <bk-alert
        type="info"
        :title="$t('使用 BKFlow 内置智能体，仅发送所选依据。请勿输入密钥或敏感数据。')" />
      <bk-alert
        v-if="savedGateway && !available"
        type="warning"
        :title="$t('当前空间未启用或平台尚未配置 BKFlow 智能体，请联系管理员。')" />
      <fieldset :disabled="readonly">
        <label>{{ $t('节点名称') }}</label>
        <bk-input
          v-model.trim="draft.name"
          :maxlength="50" />
        <label>{{ $t('决策目标') }}</label>
        <bk-input
          v-model.trim="spec.goal"
          type="textarea"
          :maxlength="2000" />
        <label>{{ $t('决策依据') }}</label>
        <bk-select
          v-model="spec.context"
          multiple
          searchable
          :disabled="readonly">
          <bk-option
            v-for="key in inputs"
            :id="key"
            :key="key"
            :name="constants[key].name + ' ' + key" />
        </bk-select>
        <label>{{ $t('决策分支') }}</label>
        <p>{{ $t('从画布连线，按顺序绑定未连接分支。证据不足时转人工，调用失败时暂停。') }}</p>
        <section
          v-for="(branch, index) in spec.branches"
          :key="branch.key">
          <bk-input
            v-model.trim="branch.name"
            :disabled="branch.key === 'review'"
            :maxlength="50" />
          <bk-input
            v-if="branch.key !== 'review'"
            v-model.trim="branch.when"
            :placeholder="$t('判断条件')"
            :maxlength="1000" />
          <span v-else>{{ $t('模型明确弃权') }}</span>
          <span>{{ target(branch.key) }}</span>
          <bk-button
            v-if="branch.key !== 'review'"
            text
            :disabled="!!flow(branch.key) || spec.branches.length <= 3"
            @click="spec.branches.splice(index, 1)">
            {{ $t('删除') }}
          </bk-button>
        </section>
        <bk-button
          v-if="!readonly"
          text
          :disabled="spec.branches.length >= 20"
          @click="add">
          {{ $t('添加分支') }}
        </bk-button>
        <label>{{ $t('输出变量') }}</label>
        <div
          v-for="key in fields"
          :key="key"
          class="output">
          <code>{{ key }}</code>
          <bk-input
            v-model.trim="aliases[key]"
            :placeholder="$t('选填变量名')" />
        </div>
      </fieldset>
      <p v-if="!readonly && !savedGateway">
        {{ $t('请先保存流程再调试') }}
      </p>
      <template v-if="templateId && !readonly && savedGateway">
        <label>{{ $t('单步调试') }}</label>
        <p>{{ $t('使用已保存的流程，不执行下游。真实决策会调用模型。') }}</p>
        <div
          v-for="key in spec.context"
          :key="key"
          class="output">
          <code>{{ key }}</code>
          <bk-input
            v-model="samples[key]"
            :disabled="!available"
            :placeholder="$t('输入本次调试值')" />
        </div>
        <bk-select
          v-model="branchKey"
          :placeholder="$t('请选择执行分支')">
          <bk-option
            v-for="b in spec.branches"
            :id="b.key"
            :key="b.key"
            :name="b.name" />
        </bk-select>
        <bk-button
          :disabled="!branchKey || loading"
          @click="run('mock')">
          {{ $t('模拟选路') }}
        </bk-button>
        <bk-button
          :disabled="loading || !available"
          @click="run('real')">
          {{ $t('真实决策') }}
        </bk-button>
        <p
          v-if="message"
          role="status">
          {{ message }}
        </p>
        <div v-if="preview.length">
          <label>{{ $t('选路预览（未执行下游）') }}</label>
          <div
            v-for="item in preview"
            :key="item.flow_id"
            class="output">
            <span>{{ item.name }} → {{ target(draft.conditions[item.flow_id].decision_key) }}</span>
            <span>{{ item.matched ? $t('命中') : $t('未命中') }}</span>
          </div>
        </div>
      </template>
      <footer>
        <bk-button
          v-if="!readonly"
          theme="primary"
          @click="save">
          {{ $t('确定') }}
        </bk-button>
        <bk-button @click="close">
          {{ $t('取消') }}
        </bk-button>
      </footer>
    </div>
  </bk-sideslider>
</template>
<script>
  import axios from 'axios';

  const fields = ['selected_branch', 'decision_status', 'reason', 'evidence', 'decision_id'];
  export default {
    name: 'AiDecisionConfig',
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
      return { preview: [], draft, spec: draft.ai_decision, fields, aliases, samples: {}, loading: false, branchKey: '', message: '' };
    },
    computed: {
      inputs() {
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
          if (v.is_sensitive || v.sensitive || v.is_secret
            || /password|secret|token|credential|private_key|密码|密钥|凭证/i.test(key + v.name + v.custom_type)) return false;
          return v.source_type !== 'component_outputs'
            || Object.keys(v.source_info || {}).every(id => upstream.has(id) && id !== this.draft.id);
        });
      },
    },
    methods: {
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
      async run(mode) {
        if (!this.savedGateway || JSON.stringify(this.spec) !== JSON.stringify(this.savedGateway.ai_decision)
          || JSON.stringify(this.draft.outgoing) !== JSON.stringify(this.savedGateway.outgoing)) {
          this.warn(this.$t('请先保存流程再调试'));
          return;
        }
        if (mode === 'real' && this.spec.context.some(key => !this.samples[key])) {
          this.warn(this.$t('请填写调试值'));
          return;
        }
        this.preview = [];
        this.loading = true;
        this.message = '';
        try {
          const { data } = await axios.post('api/template/debug/step_run/', {
            space_id: this.spaceId, template_id: this.templateId, node_id: this.draft.id, mode,
            input_overrides: mode === 'real' ? this.samples : {},
            mock_outputs: mode === 'mock' ? { selected_branch: this.branchKey } : {},
          }, { timeout: 75000, businessErrorFormatter: () => null });
          const result = data.data;
          this.preview = ((result || {}).condition_results || []).filter(item => this.draft.conditions[item.flow_id]);
          const selected = this.preview.find(c => c.matched);
          this.message = selected ? [selected.name, result.decision?.reason].filter(Boolean).join(' · ')
            : (result || {}).error_detail?.message || data.message || this.$t('调试失败');
        } finally {
          this.loading = false;
        }
      },
    },
  };
</script>
<style scoped lang="scss">
.decision-form {
  padding: 24px;
  color: #63656e;
  font-size: 13px;
  fieldset { border: none; margin: 0; padding: 0; min-width: 0; }
  label { display: block; margin: 20px 0 8px; color: #313238; font-weight: 600; }
  p { margin: 8px 0; line-height: 20px; overflow-wrap: anywhere; }
  section, .output {
    display: grid;
    grid-template-columns: 128px 1fr 110px 40px;
    align-items: center;
    gap: 10px;
    margin-bottom: 8px;
    span { overflow-wrap: anywhere; }
  }
  .output { grid-template-columns: 144px 1fr; }
  .bk-select { margin-bottom: 10px; }
  footer { margin-top: 24px; }
}
</style>
