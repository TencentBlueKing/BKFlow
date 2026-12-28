const assert = require('assert');
const fs = require('fs');
const path = require('path');
const load = require('./helpers/loadSourceModule')();
const { executionPlugin } = load('views/template/TemplateEdit/canvasDecision.js');
const extendCanvas = require('../build/canvas-decision-loader');

const dist = path.dirname(require.resolve('@blueking/bkflow-canvas-editor-vue2/flow-execute'));
const entry = fs.readFileSync(path.join(dist, 'flow-execute.esm.js'), 'utf8');
const island = entry.match(/create-vue3-island-[\w-]+\.js/)[0];
const source = extendCanvas(fs.readFileSync(path.join(dist, island), 'utf8'));
assert(source.includes('decision.executionPlugin(Zbe(B), B, _, Q6, L)'));

// 用 SDK 实际的执行插件及目标状态配色验证失败、跳过等状态。
const start = source.indexOf('N3 = "#48A397"');
const end = source.indexOf('function aM(', start);
assert(start > 0 && end > start);
// eslint-disable-next-line no-new-func
const { Zbe, Q6 } = new Function(`const ${source.slice(start, end)} return { Zbe, Q6 };`)();
const info = { phase: 'routing', proposed_branch: 'memory', selected_flow_ids: ['memory'] };
const states = { value: {
  ai: { status: 'FINISHED', ai_decision: info },
  task: { status: 'FAILED' },
} };
const pipeline = { value: { gateways: { ai: { ai_decision: {} } } } };
const original = Zbe(states);
const plugin = executionPlugin(original, states, pipeline, Q6, getter => ({
  get value() {
    return getter();
  },
}));
const edge = { id: 'memory', source: { nodeId: 'ai' }, target: { nodeId: 'task' } };
assert.strictEqual(plugin.decorateEdge(edge), undefined);
info.phase = 'routed';
for (const status of ['FINISHED', 'FAILED', 'SUSPENDED', 'REVOKED', 'SKIP']) {
  states.value.task.status = status;
  assert.deepStrictEqual(plugin.decorateEdge(edge), { ...Q6(states.value.task), className: 'bkflow-decision-hit' });
}
info.selected_flow_ids = [];
assert.strictEqual(plugin.decorateEdge(edge), undefined);
info.selected_flow_ids = ['disk'];
assert.strictEqual(plugin.decorateEdge(edge), undefined);
states.value.ai.status = 'RUNNING';
assert.strictEqual(plugin.decorateEdge({ ...edge, id: 'disk' }), undefined);
states.value.ai.status = 'FINISHED';
states.value.task.status = 'CREATED';
pipeline.value.gateways = { other: { ai_decision: {} } };
assert.strictEqual(plugin.decorateEdge(edge), undefined);
pipeline.value.gateways = {};
assert.deepStrictEqual(plugin.decorateEdge(edge), original.decorateEdge(edge));
