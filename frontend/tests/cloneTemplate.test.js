const assert = require('assert');
const createLoader = require('./helpers/loadSourceModule');

const requests = [];
const record = method => async (url, body) => {
  requests.push({ method, url, body });
  return { data: { result: true, data: { id: 42 } } };
};
const load = createLoader(new Proxy({
  vuex: require('vuex'),
  axios: { post: record('post'), put: record('put') },
  '@/utils/validatePipeline.js': { isPipelineDataValid: () => ({ result: true }) },
  '@/utils/tplTabCount.js': { setTab() {} },
}, {
  has: (target, id) => id !== '@/config/i18n/index.js',
  get: (target, id) => target[id] || {},
}));
const store = load('store/modules/template.js').default;
const editor = load('views/template/TemplateEdit/index.vue').default;

async function run() {
  global.window = {};
  const state = {
    ...store.state,
    name: 'copy',
    description: 'edited',
    template_labels: [{ id: 5 }],
    activities: { child: { type: 'SubProcess', template_id: '17' } },
    triggers: [],
    enable_webhook: true,
  };
  const routes = [];
  const page = {
    type: 'clone',
    templateId: '12',
    spaceId: 8,
    isEnableVersionManage: true,
    checkDirtyData: () => false,
    saveTemplateData: data => store.actions.saveTemplateData({ state }, data),
    saveTempSnapshoot() {},
    $bkMessage() {},
    $route: { query: { space_id: 8, templateId: '12' } },
    $router: { replace: route => routes.push(route) },
    handleSaveRedirect: editor.methods.handleSaveRedirect,
  };
  await Promise.all([editor.methods.saveTemplate.call(page), editor.methods.saveTemplate.call(page)]);
  assert.strictEqual(requests.length, 1);
  const { method, url, body } = requests[0];
  assert.strictEqual(method, 'post');
  assert.strictEqual(url, 'api/template/admin/12/clone/');
  assert.strictEqual(body.pipeline_tree.activities.child.template_id, '17');
  assert.deepStrictEqual(body.labels, [5]);
  assert.strictEqual(body.desc, 'edited');
  assert(!('triggers' in body || 'enable_webhook' in body));
  assert.deepStrictEqual(routes, [{
    name: 'templatePanel',
    params: { type: 'view', templateId: 42 },
    query: { space_id: 8, templateId: 42 },
  }]);

  await page.saveTemplateData({ templateId: '12', spaceId: 8 });
  await page.saveTemplateData({ common: true });
  assert.deepStrictEqual(requests.slice(1).map(item => [item.method, item.url]), [
    ['put', 'api/template/12/'],
    ['post', 'api/common_template/'],
  ]);
}

run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
