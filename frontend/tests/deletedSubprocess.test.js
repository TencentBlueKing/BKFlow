const assert = require('assert');
const createLoader = require('./helpers/loadSourceModule');

const mocks = new Proxy({
  vuex: require('vuex'),
  '@/utils/tools.js': { deepClone: value => JSON.parse(JSON.stringify(value)) },
}, {
  has: (target, id) => id !== '@/config/i18n/index.js',
  get: (target, id) => target[id] || {},
});
const load = createLoader(mocks);
const store = load('store/modules/template.js').default;
const editor = load('views/template/TemplateEdit/index.vue').default;
const panel = load('views/template/TemplateEdit/NodeConfig/NodeConfig.vue').default;

async function run() {
  const state = store.state;
  const isDeletedSubprocess = store.getters.isDeletedSubprocess(state);
  const detail = { pipeline_tree: {}, subprocess_info: [] };
  const setDetail = data => store.mutations.setTemplateData.call({ commit() {} }, state, data);
  setDetail(detail);
  assert.strictEqual(isDeletedSubprocess('12'), false);
  setDetail({ ...detail, deleted_subprocess_ids: [12] });
  store.mutations.addDeletedSubprocessIds(state, [13]);
  assert(isDeletedSubprocess(13));

  const node = { id: 'child', type: 'SubProcess', template_id: '12', name: 'old' };
  const requests = [];
  const vm = {
    isDeletedSubprocess,
    isSubflow: true,
    atomTypeList: { subflow: [] },
    loadTemplateData: async ({ templateId }) => {
      requests.push(templateId);
      return { name: 'active' };
    },
    getSubflowDetail: () => assert.fail('unexpected preview'),
    nodeConfig: node,
  };
  vm.basicInfo = await panel.methods.getNodeBasic.call(vm, node);
  await panel.methods.initData.call(vm);
  assert.strictEqual(vm.basicInfo.tpl, '12');
  assert.deepStrictEqual(requests, []);

  const messages = [];
  const page = {
    activities: { child: node },
    isDeletedSubprocess,
    validateConnectFailList: [],
    markInvalidNode() {},
    getNodeErrorMessage: editor.methods.getNodeErrorMessage,
    $bkMessage: ({ message }) => messages.push(message),
    get hasDeletedSubprocess() { return editor.computed.hasDeletedSubprocess.call(this); },
  };
  const validate = () => editor.methods.validateAtomNode.call(page);
  assert.strictEqual(validate(), false);
  assert.deepStrictEqual(page.validateConnectFailList, ['child']);
  assert.match(messages[0], /子流程已删除/);
  await editor.methods.buildSubprocessInfoFromTree.call(page, page);
  assert.deepStrictEqual(page.constructedSubprocessInfo, []);

  vm.updateBasicInfo = panel.methods.updateBasicInfo;
  vm.$set = (obj, key, value) => { obj[key] = value; };
  vm.inputs = [];
  vm.clearParamsSourceInfo = async () => {};
  vm.tplChange = ({ id }) => requests.push(id);
  await panel.methods.onPluginOrTplChange.call(vm, { id: 11, name: 'active' });
  assert.strictEqual(isDeletedSubprocess(vm.basicInfo.tpl), false);
  assert.deepStrictEqual(requests, [11]);
  page.activities.child = { ...node, template_id: vm.basicInfo.tpl };
  assert.strictEqual(validate(), true);
  await panel.methods.getNodeBasic.call(vm, page.activities.child);
  assert.deepStrictEqual(requests, [11, 11]);
  delete page.activities.child;
  assert.strictEqual(validate(), true);
  store.mutations.resetTemplateData(state);
  assert.strictEqual(isDeletedSubprocess(12), false);
}

run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
