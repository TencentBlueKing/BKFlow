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
  line: { id, source: { id: source }, target: { id: 'target-' + id }, condition },
});

add('decision', true);
const gate = state.gateways.decision;
connect('first', 'decision');
connect('first', 'decision');
assert.deepStrictEqual(gate.outgoing, ['first']);
connect('second', 'decision');
connect('third', 'decision');
assert.deepStrictEqual(Object.values(gate.conditions).map(c => c.decision_key), ['branch_1', 'branch_2', 'review']);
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
  locations: ['decision', 'ordinary'].map(id => ({ id, type: 'branchgateway' })),
  activities: {},
  gateways: state.gateways,
  lines: [],
});
assert.strictEqual(cells[0].data.isDecision, true);
assert.deepStrictEqual(cells[0].size, { width: 188, height: 52 });
assert.deepStrictEqual(cells[1].size, { width: 34, height: 34 });
assert.strictEqual(cells[1].data.isDecision, undefined);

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
