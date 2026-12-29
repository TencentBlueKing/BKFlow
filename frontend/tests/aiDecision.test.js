const assert = require('assert');
const createLoader = require('./helpers/loadSourceModule');

const load = createLoader({
  '@/store': {},
  './formatLayout': {},
  '@/utils/nodeFilter.js': {},
  '@/utils/uuid.js': {},
  '@/utils/tools.js': { deepClone: value => JSON.parse(JSON.stringify(value)) },
  '@/utils/validatePipeline.js': {},
  '@/components/canvas/StageCanvas/data.js': {},
  '@/utils/uniformApi.js': {},
});
const { mutations, state } = load('store/modules/template.js').default;
const add = (id, isDecision) => mutations.setGateways(state, {
  type: 'add',
  location: { id, type: 'branchgateway', isDecision },
});
const connect = (id, source, condition) => mutations.setLine(state, {
  type: 'add',
  line: { id, source: { id: source }, target: { id: `target-${id}` }, condition },
});

add('decision', true);
const gate = state.gateways.decision;
connect('first', 'decision');
connect('first', 'decision');
assert.deepStrictEqual(gate.outgoing, ['first']);
connect('second', 'decision');
connect('third', 'decision');
const expectedBranches = ['branch_1', 'branch_2', 'review'];
assert.deepStrictEqual(gate.outgoing, ['first', 'second', 'third']);
assert.deepStrictEqual(gate.ai_decision.branches.map(branch => branch.key), expectedBranches);
gate.outgoing.forEach((lineId, index) => {
  const branch = gate.ai_decision.branches[index];
  assert.strictEqual(gate.conditions[lineId].decision_key, branch.key);
  assert.strictEqual(gate.conditions[lineId].name, branch.name);
});
const old = gate.conditions.second;
mutations.setLine(state, { type: 'delete', line: { id: 'second' } });
mutations.setLine(state, { type: 'delete', line: { id: 'first' } });
connect('reconnect', 'decision', old);
connect('replacement', 'decision');
assert.strictEqual(gate.conditions.reconnect.decision_key, 'branch_2');
assert.strictEqual(gate.conditions.replacement.decision_key, 'branch_1');
assert.strictEqual(gate.conditions.third.decision_key, 'review');

mutations.setGateways(state, {
  type: 'copy',
  location: { id: 'copy', type: 'branchgateway', oldSouceId: 'decision' },
});
state.gateways.copy.ai_decision.branches[0].name = 'changed';
assert.notStrictEqual(gate.ai_decision.branches[0].name, 'changed');
assert.deepStrictEqual(state.gateways.copy.conditions, {});
add('ordinary', false);
connect('normal', 'ordinary');
assert.strictEqual(state.gateways.ordinary.ai_decision, undefined);
assert.strictEqual(state.gateways.ordinary.conditions.normal.evaluate, '1 == 1');

const { graphToJson } = load('utils/graphJson.js');
const cells = graphToJson({
  locations: [
    { id: 'decision', type: 'branchgateway', width: 188, height: 52 },
    { id: 'ordinary', type: 'branchgateway' },
    { id: 'task', type: 'tasknode' },
  ],
  activities: {},
  gateways: state.gateways,
  lines: [],
});
assert.strictEqual(cells[0].data.isDecision, true);
assert.strictEqual(cells[0].data.type, 'branch-gateway');
assert.deepStrictEqual(cells[0].size, cells[2].size);
assert.deepStrictEqual(cells[0].size, { width: 154, height: 54 });
assert.deepStrictEqual(cells[1].size, { width: 34, height: 34 });
assert.strictEqual(cells[1].data.isDecision, undefined);

const task = createLoader({ '@/constants/index.js': {} })('components/canvas/ProcessCanvas/components/nodes/task.vue').default;
assert.strictEqual(task.computed.decisionTitle.call({ node: { isDecision: true } }), 'AI 决策');
assert.strictEqual(task.computed.decisionTitle.call({ node: {} }), undefined);
const header = node => task.computed.header.call({ node });
assert.strictEqual(header({ stage_name: '检查' }), '检查');
assert.strictEqual(header({ isDecision: true, name: 'AI 决策' }), '');
assert.strictEqual(header({ isDecision: true, name: '故障分析' }), '');
assert.strictEqual(header({ isDecision: true, status: 'FAILED', decisionPhase: '选路失败' }), '选路失败');

const ui = createLoader({ './ExecuteInfo/NodeLog.vue': {} });
const config = ui('views/template/TemplateEdit/AiDecisionConfig.vue').default;
const constants = {
  alarm: { name: '告警', source_type: 'custom' },
  secret: { name: '凭证', is_sensitive: true },
  source: { name: '检查', source_type: 'component_outputs', source_info: { upstream: ['result'] } },
  later: { name: '后续', source_type: 'component_outputs', source_info: { downstream: ['result'] } },
};
const form = {
  constants,
  draft: gate,
  lines: [{ source: { id: 'upstream' }, target: { id: gate.id } }],
};
form.upstreamKeys = config.computed.upstreamKeys.call(form);
assert.deepStrictEqual(form.upstreamKeys, ['alarm', 'secret', 'source']);
assert.deepStrictEqual(config.computed.inputs.call(form), ['alarm', 'source']);
const record = ui('views/task/TaskExecute/DecisionRecord.vue').default;
const branchContext = {
  spec: { branches: [{ key: 'review', name: '人工复核' }] },
  gate: { conditions: { fallback: { decision_key: 'review' } } },
  pipeline: { flows: { fallback: { target: 'approval' } }, activities: { approval: { name: '审批' } }, gateways: {} },
  info: { proposed_branch: 'review' },
  ...record.methods,
};
assert.strictEqual(record.computed.selectedBranch.call(branchContext), '');
branchContext.info.selected_branch = 'review';
assert.strictEqual(record.computed.selectedBranch.call(branchContext), '人工复核 → 审批');
branchContext.info.selected_branch = 'legacy';
assert.strictEqual(record.computed.selectedBranch.call(branchContext), 'legacy');
const ctx = {
  info: { analysis: 'FINISHED', route: 'FAILED', route_version: 'g2', proposed_branch: 'review' },
  step: { version: 'p1' },
};
assert.deepStrictEqual(record.computed.logInfo.call(ctx), { state: 'FINISHED', version: 'p1' });
ctx.logStage = 'route';
assert.deepStrictEqual(record.computed.logInfo.call(ctx), { state: 'FAILED', version: 'g2' });
record.methods.showFailureLog.call(ctx);
assert.strictEqual(ctx.logStage, 'route');
assert.strictEqual(ctx.tab, 3);
assert.strictEqual(record.methods.outputValue.call(ctx, 'selected_branch'), '—');
ctx.info = { phase: 'routed', selected_branch: 'review' };
assert.strictEqual(record.methods.outputValue.call(ctx, 'selected_branch'), 'review');
ctx.info = { phase: 'analysis_failed', analysis: 'FAILED' };
record.methods.showFailureLog.call(ctx);
assert.strictEqual(ctx.logStage, 'analysis');
const debug = ui('views/template/TemplateEdit/DecisionDebug.vue').default;
assert.strictEqual(debug.computed.matched.call({ spec: gate.ai_decision, result: ctx.info }), undefined);
assert.strictEqual(debug.computed.matched.call({ spec: gate.ai_decision, result: { selected_branch: 'review' } }).key, 'review');

const draft = {
  id: 'single',
  name: '决策',
  conditions: { fallback: { decision_key: 'review', name: '转人工' } },
};
const spec = {
  goal: '判断', context: ['alarm'],
  branches: [{ key: 'deploy', name: '发布', when: '发布异常' }, { key: 'review', name: '继续观察' }],
};
let saved;
const single = {
  ...config.methods, spec, draft, inputs: ['alarm'], constants: {}, aliases: {},
  $t: key => key,
  $emit: (event, gateway) => {
    if (event === 'save') saved = gateway;
  },
};
assert.strictEqual(single.removeTitle('deploy'), '至少保留一个业务分支');
single.add();
assert.strictEqual(single.removeTitle('deploy'), '删除');
spec.branches.splice(1, 1);
single.save();
assert.deepStrictEqual(saved.conditions.fallback, { decision_key: 'review', name: '继续观察' });
assert.strictEqual(debug.computed.matched.call({ spec, result: { selected_branch: 'review' } }).name, '继续观察');

const fs = require('fs');
const path = require('path');
const Vue = require('vue');
const compiler = require('vue/compiler-sfc');

function compileView(file) {
  const source = fs.readFileSync(path.join(__dirname, '../src', file), 'utf8');
  const template = compiler.parseComponent(source).template.content;
  const { code, errors } = compiler.compileTemplate({ source: template, filename: file });
  assert.deepStrictEqual(errors, []);
  const component = ui(file).default;
  return Vue.extend({
    ...component,
    ...require('vm').runInNewContext(`${code};\n({ render, staticRenderFns })`),
    methods: {
      ...component.methods,
      $t: (key, args) => key.replace('{n}', args?.n),
      $tc: key => key,
    },
  });
}

function collectNodes(node) {
  return [node, ...(node.children || []).flatMap(collectNodes)];
}

const ProcessView = compileView('components/DecisionProcess.vue');
const RecordView = compileView('views/task/TaskExecute/DecisionRecord.vue');
const DebugView = compileView('views/template/TemplateEdit/DecisionDebug.vue');
const variables = { '${alarm}': { name: '告警名称', value: '原始输入' } };
const decision = {
  selected_branch: 'review',
  reason: '证据不足',
  explanation: {
    facts: [{ source: 'alarm', summary: '仅触发一次' }, { source: 'legacy', summary: '未知变量' }],
    branches: [{ key: 'deploy', matched: false, reason: '未发生发布' }],
  },
};
function renderProcess(value) {
  const view = new ProcessView({ propsData: { spec, constants: variables, decision: value } });
  const nodes = collectNodes(view.$options.render.call(view));
  return {
    count: nodes.filter(node => node.tag === 'details').length,
    text: nodes.map(node => node.text || node.data?.domProps?.textContent).join(''),
  };
}
const once = renderProcess({ ...decision, history: [decision] });
assert.strictEqual(once.count, 0);
assert(!once.text.includes('决策历史'));
for (const label of ['判断', '告警名称', '(alarm)', '仅触发一次', 'legacy', '发布', '未命中', '未发生发布', '兜底', '继续观察']) {
  assert(once.text.includes(label), label);
}
assert(!once.text.includes('原始输入'));
assert.match(renderProcess({ selected_branch: 'deploy' }).text, /发布.*命中.*继续观察.*未使用/s);
assert.strictEqual(renderProcess({ ...decision, is_mock: true }).text, '');
assert.match(renderProcess({ evidence: ['alarm'] }).text, /告警名称/);
assert.strictEqual(renderProcess({ reason: '旧数据' }).count, 0);

const gateway = { ...draft, ai_decision: spec };
const recordView = new RecordView({
  propsData: {
    gate: gateway, pipeline: { ...branchContext.pipeline, constants: variables },
    step: { ai_decision: { ...decision, analysis: 'FINISHED', proposed_branch: 'deploy' } },
    nodeConfig: {}, phase: '选路成功',
  },
});
const debugView = new DebugView({
  propsData: { gateway, constants, targets: { review: '审批' }, templateId: 1, spaceId: 1 },
});
function processProps(view) {
  return collectNodes(view.$options.render.call(view)).find(node => node.componentOptions?.tag === 'DecisionProcess')?.componentOptions.propsData;
}
assert.strictEqual(processProps(recordView).decision.analysis, 'FINISHED');
assert.strictEqual(recordView.selectedBranch, '继续观察 → 审批');
assert(collectNodes(recordView.$options.render.call(recordView)).some(node => node.text === '分析建议'));
const history = [
  { status: 'failed', error: '人工终止', failure_type: 'forced', started_at: '2026-12-28T11:07:30Z', elapsed: 0 },
  { status: 'finished', ...decision, elapsed: 2 },
];
recordView.step.ai_decision = { ...decision, history, phase: 'routed', proposed_branch: 'review' };
const historyText = collectNodes(recordView.$options.render.call(recordView)).map(node => node.text)
  .join('');
assert.match(historyText, /决策历史.*第 2 次.*本次.*2\.00 秒.*分析成功.*继续观察.*第 1 次.*0\.00 秒.*强制失败.*分析被强制中止.*操作时间.*操作人.*未记录/s);
assert.strictEqual(history[0].status, 'failed');
assert.strictEqual(historyText.split('证据不足').length, 3);
assert.strictEqual(collectNodes(recordView.$options.render.call(recordView))
  .filter(node => node.componentOptions?.tag === 'DecisionProcess').length, 2);
recordView.step.ai_decision = {
  phase: 'syncing', analysis: 'RUNNING', attempt_status: 'finished', attempt_elapsed: 0.16, wait_elapsed: 1.2,
};
assert.strictEqual(recordView.stages[0].elapsed, 0.16);
assert.strictEqual(recordView.stages[0].status, 'FINISHED');
assert.strictEqual(recordView.stages[1].name, '引擎等待');
assert.strictEqual(recordView.stages[1].elapsed, 1.2);
assert.strictEqual(recordView.canForce, false);
recordView.step.ai_decision = { phase: 'analyzing', force_version: 'v1' };
assert.strictEqual(recordView.canForce, false);
recordView.canRetry = true;
assert.strictEqual(recordView.canForce, true);
for (const phase of ['routing', 'paused', 'routed', 'revoked']) {
  recordView.step.ai_decision = { phase, force_version: 'v1' };
  assert.strictEqual(recordView.canForce, false);
}
recordView.step.ai_decision = { phase: 'analyzing', is_mock: true, force_version: 'v1' };
assert.strictEqual(recordView.canForce, false);
assert.strictEqual(recordView.startTime(null), '—');
assert.strictEqual(recordView.attemptLabel({ status: 'failed', failure_type: 'timeout' }), '分析超时');
assert.strictEqual(recordView.attemptLabel({ status: 'failed', failure_type: 'invalid_response' }), '响应解析失败');
recordView.step.ai_decision = { ...decision, is_mock: true, phase: 'routed' };
assert.strictEqual(processProps(recordView), undefined);
assert.strictEqual(recordView.outputValue('reason'), '—');
assert.strictEqual(recordView.outputValue('evidence'), '—');
recordView.step.ai_decision = { is_mock: true, phase: 'analyzing', analysis: 'RUNNING' };
assert.strictEqual(recordView.displayPhase, '执行中');
debugView.result = decision;
assert.strictEqual(processProps(debugView).decision, decision);
debugView.mode = 'mock';
assert.strictEqual(processProps(debugView), undefined);
