const assert = require('assert');
const fs = require('fs');
const path = require('path');
const Vue = require('vue');
const VueRouter = require('vue-router');
const createLoader = require('./helpers/loadSourceModule');

global.window = { SITE_URL: '/', getCookie: () => '' };

async function run() {
  const configs = {
    1: { enable_new_canvas: 'false', canvas_mode: 'horizontal' },
    2: { enable_new_canvas: 'true', canvas_mode: 'vertical' },
    3: { enable_new_canvas: 'true', canvas_mode: 'horizontal' },
    4: { enable_new_canvas: 'true' },
  };
  const axios = {
    async get(url, { params: { id, name } }) {
      assert.strictEqual(url, '/api/space/config/' + id + '/check_space_config/');
      const value = configs[id][name];
      return { data: { result: true, data: { value } } };
    },
  };
  // 使用真实的根 store 和空间配置模块，跳过与画布路由无关的模块。
  const mocks = { axios, vue: Vue, '@blueking/platform-config': {} };
  for (const file of fs.readdirSync(path.resolve(__dirname, '../src/store/modules'))) {
    if (file !== 'spaceConfig.js') mocks['./modules/' + path.parse(file).name] = {};
  }
  const store = createLoader(mocks)('store/index.js').default;
  const load = createLoader({
    '@/store/index.js': store,
    '@/mixins/permission.js': {},
    '@/views/template/TemplateEdit/flowEditApi.js': { fetchFlowDetail: async () => ({ space_id: 3 }) },
    './ConfigDetail.vue': {},
    'bk-magic-vue': {},
    'vue-router': VueRouter,
  });
  const router = load('router/index.js').default;
  const { getCanvasRoute, getTaskExecuteRoute, getTaskExecuteRouteSync, useIframeCanvas } = load('utils/canvasRoute.js');
  const query = { type: 'mock' };
  assert.strictEqual(getTaskExecuteRouteSync(17, 3).name, 'taskExecute');
  for (const id of [1, 2, 3, 4]) {
    const flow = await getCanvasRoute(9, id, query);
    const task = await getTaskExecuteRoute(17, id, query);
    assert.strictEqual(flow.name, id === 3 ? 'templateDetail' : 'templatePanel');
    assert.strictEqual(router.resolve(flow).route.path, '/template/' + (id === 3 ? 'detail/' : 'view/') + '9/');
    assert.deepStrictEqual(flow.query, query);
    assert.strictEqual(task.name, id === 3 ? 'taskExecuteDetail' : 'taskExecute');
    assert.deepStrictEqual(task, getTaskExecuteRouteSync(17, id, query));
    assert.deepStrictEqual(task.query, { instanceId: 17, type: 'mock' });
    assert.strictEqual(task.params.spaceId, id);
    assert.strictEqual(router.resolve(task).route.path, '/taskflow/' + (id === 3 ? 'execute-detail/' : 'execute/') + id + '/');
  }
  assert.strictEqual((await getCanvasRoute(9)).name, 'templateDetail');
  assert.strictEqual((await getTaskExecuteRoute(17)).name, 'taskExecute');

  const calls = [];
  configs[6] = { enable_new_canvas: 'true', canvas_mode: 'horizontal' };
  const read = axios.get;
  axios.get = (url, options) => {
    calls.push(options.params.name);
    return read(url, options);
  };
  const [flow, task] = await Promise.all([getCanvasRoute(9, 6), getTaskExecuteRoute(17, '6')]);
  assert.strictEqual(flow.name, 'templateDetail');
  assert.strictEqual(task.name, 'taskExecuteDetail');
  assert.deepStrictEqual(calls, ['enable_new_canvas', 'canvas_mode']);
  axios.get = read;

  const configMethods = load('views/admin/Space/SpaceConfig/index.vue').default.methods;
  const page = {
    ...configMethods,
    $store: store,
    spaceId: 1,
    $t: text => text,
    $delete: () => {},
    $bkMessage: () => {},
    loadConfigs: () => {},
    updateSpaceConfig: async ({ name, text_value }) => {
      configs[1][name] = text_value;
      return { result: true };
    },
    deleteSpaceConfig: async () => {
      configs[1].enable_new_canvas = 'false';
      return { result: true };
    },
  };
  await page.handleSave({ name: 'enable_new_canvas', space_id: 1, text_value: 'true' });
  assert.strictEqual(getTaskExecuteRouteSync(17, '1').name, 'taskExecuteDetail');
  await page.handleSave({ name: 'canvas_mode', space_id: 1, text_value: 'vertical' });
  assert.strictEqual(getTaskExecuteRouteSync(17, 1).name, 'taskExecute');
  await page.handleSave({ name: 'canvas_mode', space_id: 1, text_value: 'horizontal' });
  assert.strictEqual(getTaskExecuteRouteSync(17, 1).name, 'taskExecuteDetail');
  page.pendingResetRow = { id: 42, name: 'enable_new_canvas' };
  await page.confirmReset();
  assert.strictEqual(getTaskExecuteRouteSync(17, 1).name, 'taskExecute');

  // 失败后可重试，刷新配置前发出的慢请求不能重新打开开关。
  axios.get = async () => { throw new Error('offline'); };
  const [offlineFlow, offlineTask] = await Promise.all([getCanvasRoute(9, 5), getTaskExecuteRoute(17, 5)]);
  assert.strictEqual(offlineFlow.name, 'templatePanel');
  assert.strictEqual(offlineTask.name, 'taskExecute');
  axios.get = async () => ({ data: { result: false, data: { value: 'true' } } });
  assert.strictEqual((await getTaskExecuteRoute(17, 5)).name, 'taskExecute');
  let finish;
  axios.get = () => new Promise((resolve) => { finish = resolve; });
  const slow = getCanvasRoute(9, 5);
  configs[5] = { enable_new_canvas: 'false', canvas_mode: 'horizontal' };
  axios.get = read;
  await page.refreshCanvasRoute('enable_new_canvas', 5);
  finish({ data: { result: true, data: { value: 'true' } } });
  assert.strictEqual((await slow).name, 'templatePanel');
  assert.strictEqual(getTaskExecuteRouteSync(17, 5).name, 'taskExecute');

  const iframe = (isIframe, useCanvasEditor) => useIframeCanvas(isIframe, { useCanvasEditor });
  assert.strictEqual(iframe(true, 'true'), true);
  assert.strictEqual(iframe(false, 'true'), false);
  assert.strictEqual(iframe(true, 'false'), false);
  assert.strictEqual(iframe(true), false);

  const header = load('views/task/TaskExecute/TaskOperationHeader.vue').default;
  const embedded = { ...header.methods, isIframe: true, $route: { query: { useCanvasEditor: 'true' } } };
  assert.strictEqual(header.computed.showJumpToFlowIcon.call(embedded), false);
  embedded.$route.query.ifShowJumpToFlowBtn = 'true';
  assert.strictEqual(header.computed.showJumpToFlowIcon.call(embedded), true);
  const messages = [];
  window.parent = { postMessage: message => messages.push(message) };
  await embedded.handleLinkClick();
  assert.deepStrictEqual(messages, [{ eventName: 'jump-to-flow' }]);
  const parentUrl = await header.methods.onViewFatherProcessExecute.call({
    $router: router, spaceId: 3, parentTaskInfo: { task_id: 42 },
  });
  assert.ok(parentUrl.endsWith('/taskflow/execute-detail/3/?instanceId=42'));
  console.log('canvas routing passed');
}

run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
