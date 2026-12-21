const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const createLoader = require('./helpers/loadSourceModule');

async function testSharedTemplateSelection() {
  const mocks = {
    vuex: {mapActions: () => ({}), mapMutations: () => ({})},
    'moment-timezone': {},
  };
  for (const name of [
    '@/api/cancelRequest.js', '@/components/common/base/NoData.vue', '@/mixins/tableHeader.js',
    '../mixins/tableCommon.js', '../common/TableOperate.vue', './CreateTaskSideslider.vue',
    './CreateTemplateDialog.vue', '../common/LabelCascade.vue', './label-cell.vue',
    '@/components/common/Individualization/UserDisplayName.vue', '@/utils/bus.js',
  ]) mocks[name] = {};

  global.window = {ENABLE_MULTI_TENANT_MODE: true, TENANT_ID: 'test'};
  const component = createLoader(mocks)('views/admin/Space/Template/index.vue').default;
  const own = {id: 1, tenant_id: 'test'};
  const shared = {id: 2, tenant_id: 'system'};
  const nextPage = {id: 3, tenant_id: 'test'};
  const requests = [];
  const ctx = {
    ...component.methods,
    spaceId: 100,
    templateList: [own, shared],
    selectedTpls: [],
    getQueryData: () => ({}),
    loadTemplateList: async () => ({result: true, data: {results: [own, shared, nextPage]}}),
    deleteTemplate: async data => { requests.push(data); return {result: false, data: {}}; },
    updateTemplateLabel: () => assert.fail('共享标签应为只读'),
  };
  for (const mode of ['current', 'full']) {
    await ctx.onSelectTplAll(mode);
    const ids = mode === 'current' ? [1] : [1, 3];
    assert.deepStrictEqual(ctx.selectedTpls.map(row => row.id), ids);
    assert.ok(component.computed.crtPageSelectedAll.call(ctx));
    ctx.selectedTpls.push(shared);
    await ctx.batchDeleteConfirm();
    assert.deepStrictEqual(requests.pop(), {space_id: 100, is_full: false, template_ids: ids});
    ctx.onToggleTplAll(false);
    assert.deepStrictEqual(ctx.selectedTpls, []);
  }
  ctx.onToggleTplItem(true, shared);
  assert.deepStrictEqual(ctx.selectedTpls, []);
  await ctx.onConfirmEditLabel(shared, [{id: 10}]);
  await ctx.onDeleteConfirm(shared);
  assert.deepStrictEqual(requests, []);
  for (const entry of ['index.html', 'index-dev.html']) {
    const html = fs.readFileSync(path.resolve(__dirname, '..', entry), 'utf8');
    const declaration = html.match(/var ENABLE_GLOBAL_TENANT_SPACE_CREATE = (.+)/);
    assert.ok(declaration);
    assert.strictEqual(declaration[1].trim(), entry === 'index-dev.html'
      ? 'false' : '{{ ENABLE_GLOBAL_TENANT_SPACE_CREATE|yesno:"true,false" }}');
  }
}

async function run() {
  await testSharedTemplateSelection();
  const { buildUserNavigationActions } = createLoader()('utils/userNavigation.js');
  const logout = () => {};
  for (const value of [undefined, null, '', 'None', 'undefined', 'javascript:alert(1)', '/relative']) {
    const actions = buildUserNavigationActions({iamUrl: value, userUrl: value, translate: x => x, logout});
    assert.strictEqual(actions.length, 1);
    assert.strictEqual(actions[0].handle, logout);
  }
  const configured = buildUserNavigationActions({
    iamUrl: 'https://iam.example/', userUrl: 'https://user.example/', translate: x => x, logout,
  });
  assert.deepStrictEqual(configured.map(action => action.href), [
    'https://iam.example', 'https://user.example/personal-center', undefined,
  ]);
  const calls = [];
  const axios = {
    post: async (url, data) => { calls.push({url, data}); return {data: {result: true}}; },
    patch: async (url, data) => { calls.push({url, data}); return {data: {result: true}}; },
  };
  const store = createLoader({axios})('store/modules/system.js').default;
  for (const enabled of [false, true]) {
    global.window = {ENABLE_MULTI_TENANT_MODE: enabled, TENANT_ID: enabled ? 'tenant-a' : ''};
    await store.actions.updateSpaceConfig({}, {name: 'create'});
    const createCall = calls.pop();
    assert.strictEqual(Object.hasOwn(createCall.data, 'tenant_id'), enabled);
    if (enabled) assert.strictEqual(createCall.data.tenant_id, 'tenant-a');
    await store.actions.updateSpaceConfig({}, {id: 1, name: 'edit', tenant_mode: 'single', tenant_id: 'tenant-a'});
    const editCall = calls.pop();
    assert.strictEqual(Object.hasOwn(editCall.data, 'tenant_id'), false);
    assert.strictEqual(Object.hasOwn(editCall.data, 'tenant_mode'), false);
    await store.actions.updateSpaceConfig({}, {id: 2, name: 'edit', app_code: 'flow', tenant_mode: 'global'});
    assert.deepStrictEqual(calls.pop().data, {id: 2, name: 'edit'});
  }
  const source = fs.readFileSync(path.resolve(__dirname, '../../bkflow/pipeline_plugins/static/components/notify/v1_0.js'), 'utf8');
  for (const data of [
    [{type: 'mail', label: '邮件', is_active: true}, {type: 'sms', label: '短信', is_active: false}],
    [{type: 'mail', name: '邮件', enabled: true}, {type: 'sms', name: '短信', enabled: false}],
  ]) {
    const context = {gettext: x => x, show_msg: () => {}, $: {atoms: {}, context: {get: () => '/'}, ajax: ({success}) => success({result: true, data})}};
    vm.runInNewContext(source, context);
    const form = {items: []};
    context.$.atoms.bk_notify[0].methods._tag_init.call(form);
    assert.deepStrictEqual(JSON.parse(JSON.stringify(form.items)), [{name: '邮件', value: 'mail'}]);
  }
  console.log('tenant compatibility: legacy/modern channels and space create/edit passed');
}
run().catch(error => { console.error(error); process.exitCode = 1; });
