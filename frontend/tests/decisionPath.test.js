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

// 经实际 SDK 命令和历史栈验证修改、互换、删除及撤销，避免仅覆盖旧画布 Vuex。
const decision = load('views/template/TemplateEdit/canvasDecision.js');
const ref = value => ({ value });
const historySource = source.slice(source.indexOf('class Kr extends Error'), source.indexOf('function zL('));
// eslint-disable-next-line no-new-func
const historyFactory = new Function('decision', 'R', `${historySource}\nreturn BL;`)(decision, ref);
const reason = '${reason}';
const status = '${status}';
const renamed = '${renamed}';
const output = field => ({ source_info: { a: [field] } });
const gate = context => ({
  type: 'exclusive-gateway', payload: { name: '决策', ai_decision: { context, goal: reason } },
});
const model = {
  nodes: { a: { ...gate(['${input}']), id: 'a' }, b: { ...gate([reason, status]), id: 'b' } },
  meta: { variables: { [reason]: output('reason'), [status]: output('decision_status') } },
};
const history = historyFactory(model, {
  preserveMetaOnUndoRedo: true,
  excludeCommandFromHistory: cmd => cmd.type === 'model.set-meta',
});
const editor = {
  flowModel: history.currentFlowModel,
  executeCommand(command) {
    history.execute(command);
    return { status: 'applied' };
  },
};
const save = (constants) => {
  const root = { isConnected: true, dispatchEvent: event => event.detail.save(model.nodes.a.payload, constants) };
  decision.edit(root, editor, model.nodes.a, true, tree => ({ constants: tree.meta.variables }), () => 'id');
};
const current = () => editor.flowModel.value;
const refs = () => current().nodes.b.payload.ai_decision.context;
save({ [status]: output('reason'), [reason]: output('decision_status') });
assert.deepStrictEqual(refs(), [status, reason]);
save({ [renamed]: output('reason') });
assert.deepStrictEqual(refs(), [renamed]);
assert.strictEqual(current().nodes.b.payload.ai_decision.goal, reason);
history.execute({ commands: [{ type: 'model.set-meta', path: ['variables', 'unrelated'], value: {} }] });
history.undo();
assert.deepStrictEqual(refs(), [status, reason]);
assert.deepStrictEqual(current().meta.variables[status], output('reason'));
assert(!current().meta.variables[renamed]);
history.redo();
assert.deepStrictEqual(refs(), [renamed]);
assert.deepStrictEqual(current().meta.variables, { [renamed]: output('reason'), unrelated: {} });
assert.strictEqual(decision.pollDelay(3000, {}, {}, true), 3000);
assert.strictEqual(decision.pollDelay(3000, {}, { gateways: { a: { ai_decision: {} } } }, true), 250);
assert.strictEqual(decision.pollDelay(3000, { a: { ai_decision: { phase: 'analyzing' } } }, {}, false), 500);
assert.strictEqual(decision.pollDelay(3000, { a: { ai_decision: { phase: 'routed' } } }, {}, false), 3000);

// 快捷面板新增后继时，保留普通网关间距，AI 卡片使用实际宽度。
const layout = source.slice(source.indexOf('function rt(Pe) {\n      const lt = W();'), source.indexOf('function yt(Pe, lt) {'));
const nodes = {
  ai: { ...gate([]), position: { x: 20 } },
  gateway: { type: 'exclusive-gateway', position: { x: 20 } },
};
const getEditor = () => ({ flowModel: { value: { nodes } } });
// eslint-disable-next-line no-new-func
const makeLayout = new Function('decision', 'W', 'be', 'P3', `${layout}\nreturn rt;`);
const nextX = makeLayout(decision, getEditor, () => ({ width: 64 }), 100);
assert.strictEqual(nextX('ai'), 360);
assert.strictEqual(nextX('gateway'), 184);
