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
const header = node => task.computed.header.call({ node });
assert.strictEqual(header({ stage_name: '检查' }), '检查');
assert.strictEqual(header({ isDecision: true, name: 'AI 决策' }), '');
assert.strictEqual(header({ isDecision: true, name: '故障分析' }), 'AI 决策');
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
