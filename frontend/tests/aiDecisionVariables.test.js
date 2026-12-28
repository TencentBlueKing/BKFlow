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
const alarm = '${alarm}';
const renamed = '${renamed}';
const other = '${alarm_extra}';
const decision = { context: [alarm, other], goal: alarm };
state.gateways = {
  first: { name: '决策', ai_decision: decision },
  second: { ai_decision: { context: [alarm] } },
  ordinary: { conditions: { line: { evaluate: alarm } } },
};
state.constants = {
  [alarm]: { key: alarm, index: 0, source_info: {} },
  [other]: { key: other, index: 1, source_info: {} },
};

const citedList = load('views/template/TemplateEdit/TemplateSetting/TabGlobalVariables/VariableCitedList.vue').default;
const groups = citedList.computed.list.call({
  groups: [{ id: 'activities', name: '任务节点' }],
  citedList: { activities: ['first', 'task'] },
  activities: { task: { name: '插件' } },
  gateways: state.gateways,
});
assert.deepStrictEqual(groups[0].data, [{ id: 'first', name: '决策' }, { id: 'task', name: '插件' }]);

mutations.editVariable(state, { key: alarm, variable: { ...state.constants[alarm], key: renamed } });
assert.deepStrictEqual(decision.context, [renamed, other]);
assert.deepStrictEqual(state.gateways.second.ai_decision.context, [renamed]);
assert.strictEqual(decision.goal, alarm);
assert.strictEqual(state.gateways.ordinary.conditions.line.evaluate, alarm);

mutations.deleteVariable(state, renamed);
assert.deepStrictEqual(decision.context, [other]);
assert.deepStrictEqual(state.gateways.second.ai_decision.context, []);
mutations.setConstants(state, {});
assert.deepStrictEqual(decision.context, []);

const output = field => ({ source_info: { upstream: [field] } });
state.constants = { [alarm]: output('reason'), [other]: output('evidence') };
decision.context = [alarm, other];
const store = {
  commit(name, key) {
    assert.strictEqual(name, 'template/deleteVariable');
    mutations.deleteVariable(state, key);
  },
};
const saveOutputs = (constants) => {
  mutations.updateDecisionOutputs.call(store, state, { id: 'upstream', constants });
  mutations.setConstants(state, constants);
};
saveOutputs({ [other]: output('reason'), [alarm]: output('evidence') });
assert.deepStrictEqual(decision.context, [other, alarm]);
saveOutputs({ [renamed]: output('reason') });
assert.deepStrictEqual(decision.context, [renamed]);
