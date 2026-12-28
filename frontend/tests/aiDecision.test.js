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

// Vue3 SDK 的导入、导出和原生操作钩子必须与锁定的发行包匹配。
const fs = require('fs');
const path = require('path');
const dist = path.dirname(require.resolve('@blueking/bkflow-canvas-editor-vue2/flow-detail'));
const entry = fs.readFileSync(path.join(dist, 'flow-detail.esm.js'), 'utf8');
const island = entry.match(/create-vue3-island-[\w-]+\.js/)[0];
const extendCanvas = require('../build/canvas-decision-loader');
const source = fs.readFileSync(path.join(dist, island), 'utf8');
const extended = extendCanvas(source);
assert(extended.includes('decision.plugin(y)'));
assert(extended.includes('decision.isDecision(n.value) ? Q(Rce)'));
assert(source.includes('component: Rce,\n        getSize: () => ({ width: 240, height: 48 })'));
assert.throws(() => extendCanvas(source.replace('gatewayType: t.type,', '')), /hook changed/);
const adapter = load('views/template/TemplateEdit/canvasDecision.js');
const ai = {
  id: 'ai', type: adapter.nodeType('ai-decision'), payload: adapter.createPayload(x => x), position: { x: 0, y: 0 },
};
assert.deepStrictEqual(adapter.size(ai), { width: 240, height: 48 });
assert.deepStrictEqual(adapter.size({ type: ai.type }), { width: 64, height: 64 });
const transform = adapter.plugin(x => x).transformCommand;
let serial = 0;
const context = {
  flowModel: { value: { nodes: {} } },
  idGenerator() {
    serial += 1;
    return String(serial);
  },
};
const change = { commands: [{ type: 'node.add', node: ai }] };
const preview = edges => ({ previewFlowModel: () => ({ nodes: { ai }, edges }) });
const added = transform(change, preview({}), context).commands;
const edges = added.filter(c => c.edge).map(c => c.edge);
assert.strictEqual(edges.length, 3);
ai.payload = added.find(c => c.type === 'node.set-payload').value;
edges.forEach((edge, index) => {
  assert.strictEqual(ai.payload.conditions[edge.id].decision_key, expectedBranches[index]);
});
context.flowModel.value.nodes.ai = ai;
const reconnect = { commands: [{ type: 'edge.add', edge: edges[0] }] };
const replacement = { ...edges[1], id: 'new' };
const changed = transform(reconnect, preview([replacement, edges[2], edges[0]]), context);
assert.strictEqual(changed.commands.find(c => c.value).value.conditions.new.decision_key, 'branch_2');
assert.strictEqual(transform(reconnect, preview([...edges, replacement]), context).rejected, true);

// SDK 编辑页在插件服务关闭时仍需保留内置组。每次请求均使用当前空间。
async function checkCanvasApi() {
  const store = { state: { spaceId: 7 } };
  const requests = [];
  let tags = null;
  const response = data => Promise.resolve({ data: { data } });
  const api = createLoader({
    '@/store/index.js': store,
    axios: {
      get(url, options) {
        if (url === '/api/plugin_service/tags/') return response(tags);
        requests.push(options.params);
        return response({});
      },
      post(url, body) {
        requests.push(body);
        return response({});
      },
    },
  })('views/template/TemplateEdit/flowEditApi.js');
  for (const groupList of [null, [], [{ id: 1, name: '工具' }]]) {
    tags = groupList;
    const [group] = await api.fetchAllPluginGroups();
    assert.strictEqual(group.children[0].code_name, 'INNER');
    assert.deepStrictEqual(group.children.slice(1), tags || []);
  }
  await api.fetchDebugContext('42');
  assert.deepStrictEqual(requests.shift(), { template_id: 42, space_id: 7 });
  store.state.spaceId = 8;
  const input = { templateId: '43', nodeId: 'a', mode: 'real' };
  await api.fetchDebugContext('43');
  await api.fetchDebugInputSchema('43');
  await api.fetchDebugResetImpact('43');
  await api.updateNodeDebugMock(input);
  await api.runNodeDebugStep(input);
  await api.runGlobalDebug(input);
  await api.terminateDebug(input);
  await api.resetDebugResult(input);
  assert.strictEqual(requests.length, 8);
  requests.forEach((params) => {
    assert.strictEqual(params.space_id, 8);
    assert.strictEqual(params.template_id, 43);
  });
}

checkCanvasApi().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});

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
