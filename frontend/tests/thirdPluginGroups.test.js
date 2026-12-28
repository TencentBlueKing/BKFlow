const assert = require('node:assert/strict');
const test = require('node:test');
const createLoader = require('./helpers/loadSourceModule');

const load = createLoader({
  '@/constants/index.js': {},
  '@/utils/tools.js': { escapeRegExp: value => value },
  '@/components/common/base/NoData.vue': {},
  './apiPlugin.vue': {},
  '@/components/common/Individualization/UserDisplayName.vue': {},
});
const { methods } = load('views/template/TemplateEdit/NodeConfig/SelectPanel/plugin.vue').default;

function panel(tags, plugins = []) {
  return {
    ...methods,
    curTab: 'thirdParty',
    thirdPluginGroup: [],
    thirdActiveGroup: 'previous',
    thirdPartyPlugin: [],
    pagination: { current: 2, limit: 15 },
    searchStr: '',
    filterXSS: value => value,
    setThirdParScrollLoading() {},
    $store: {
      async dispatch(action) {
        if (action === 'atomForm/getThirdPluginTags') return { result: true, data: tags };
        if (action === 'atomForm/loadPluginServiceAppDetail') return { data: { tag_info: { id: 2 } } };
        assert.equal(action, 'plugin/loadBkPluginList');
        return { data: { plugins, count: plugins.length } };
      },
    },
  };
}

for (const tags of [null, []]) {
  test(`第三方插件分组为 ${JSON.stringify(tags)} 时允许进入、搜索和清空`, async () => {
    const vm = panel(tags);
    await vm.getThirdPluginGroup();
    assert.equal(vm.thirdActiveGroup, '');
    assert.equal(vm.thirdPluginTagsLoading, false);
    for (const term of ['', '通知', '']) {
      await vm.handleSearch(term);
      await vm.getThirdPartyPlugin();
      assert.deepEqual(vm.thirdPluginGroup, []);
      assert.deepEqual(vm.thirdPartyPlugin, []);
      assert.equal(vm.pagination.current, 1);
      assert.equal(vm.thirdActiveGroup, '');
    }
  });
}

test('没有分组时保留服务端返回的未分类搜索结果', async () => {
  const vm = panel([], [{ name: '通知', tag: null }]);
  await vm.handleSearch('通知');
  await vm.getThirdPartyPlugin();
  assert.equal(vm.thirdPartyPlugin[0].name, '通知');
});

test('有分组时保留默认选中、重选和搜索匹配行为', async () => {
  const vm = panel([{ id: 1 }, { id: 2 }], [{ name: '通知', tag: 2 }]);
  await vm.handleSearch('');
  assert.equal(vm.thirdActiveGroup, 1);
  vm.isThirdParty = true;
  vm.crtPlugin = 'notify';
  await vm.getThirdPluginGroup();
  assert.equal(vm.thirdActiveGroup, 2);
  await vm.handleSearch('通知');
  await vm.getThirdPartyPlugin();
  assert.equal(vm.thirdActiveGroup, 2);
  assert.deepEqual(vm.thirdPluginGroup.map(group => group.isShow), [false, true]);
  await vm.handleSearch('');
  assert.equal(vm.thirdActiveGroup, 1);
});
