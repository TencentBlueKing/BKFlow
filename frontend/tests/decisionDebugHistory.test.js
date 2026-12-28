const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const Vue = require('vue');
const compiler = require('vue/compiler-sfc');
const createLoader = require('./helpers/loadSourceModule');

const requests = [];
const load = createLoader({
  axios: {
    post(url, body) {
      assert.strictEqual(url, 'api/template/debug/step_run/');
      return new Promise((resolve, reject) => requests.push({ body, resolve, reject }));
    },
  },
});

function compile(name) {
  const file = `views/template/TemplateEdit/${name}.vue`;
  const source = fs.readFileSync(path.join(__dirname, '../src', file), 'utf8');
  const template = compiler.parseComponent(source).template.content;
  const { code, errors } = compiler.compileTemplate({ source: template, filename: file });
  assert.deepStrictEqual(errors, []);
  const component = load(file).default;
  return Vue.extend({
    ...component,
    ...vm.runInNewContext(`${code};({ render, staticRenderFns })`),
    methods: { ...component.methods, $t: (key, args) => key.replace('{n}', args?.n) },
  });
}

function content(node) {
  return node.text || (node.children || []).map(content).join('');
}

const Debug = compile('DecisionDebug');
const Compare = compile('DecisionDebugCompare');
const spec = {
  context: ['alarm'],
  branches: [{ key: 'deploy', name: '发布' }, { key: 'review', name: '观察' }],
};
const gateway = {
  id: 'gate',
  ai_decision: spec,
  conditions: { a: { decision_key: 'deploy' }, b: { decision_key: 'review' } },
};
const constants = { alarm: { name: '告警', source_type: 'custom', value: '初始值' } };
const debug = new Debug({
  propsData: { gateway, constants, targets: { deploy: '上线', review: '审批' }, spaceId: 1, templateId: 2, available: true },
});

function finish(flow, decision) {
  requests[requests.length - 1].resolve({
    data: { result: true, data: { status: 'finished', preview_flow_ids: [flow], decision } },
  });
}

async function test() {
  debug.samples.alarm = ' ';
  await debug.run();
  assert.strictEqual(requests.length, 0);
  debug.reset();
  const first = debug.run();
  await debug.run();
  assert.strictEqual(requests.length, 1);
  finish('b', {
    selected_branch: 'review',
    reason: '证据不足',
    explanation: { branches: [{ key: 'deploy', matched: false, reason: '未发生发布' }] },
  });
  await first;
  debug.samples.alarm = '新告警';
  const second = debug.run();
  finish('a', { selected_branch: 'deploy', reason: '旧版依据' });
  await second;
  const { history } = debug;
  assert.strictEqual(requests[0].body.input_overrides.alarm, '初始值');
  assert(history.every(round => round.duration >= 0));
  debug.comparing = true;
  assert(content(debug.$options.render.call(debug)).includes('返回调试'));
  const compare = new Compare({ propsData: { history, spec, constants } });
  const text = content(compare.$options.render.call(compare));
  assert.match(text, /初始值.*新告警/s);
  assert.match(text, /未命中.*未发生发布.*命中.*旧版依据/s);
  assert(text.includes('未返回分支理由'));
  debug.inspect(history[1]);
  assert.strictEqual(debug.result.selected_branch, 'review');
  assert.strictEqual(debug.comparing, false);
  assert.strictEqual(requests.length, 2);
  debug.restore(history[1]);
  assert.strictEqual(debug.result, null);
  assert.strictEqual(debug.samples.alarm, '初始值');
  debug.samples.alarm = '再次编辑';
  assert.strictEqual(history[1].inputs.alarm, '初始值');
  assert.strictEqual(requests.length, 2);

  debug.mode = 'mock';
  debug.branchKey = 'deploy';
  const mock = debug.run();
  finish('a', { selected_branch: 'deploy', is_mock: true });
  await mock;
  assert.deepStrictEqual(requests[2].body.input_overrides, {});
  debug.reset();
  debug.restore(history[0]);
  assert.strictEqual(debug.branchKey, 'deploy');
  assert.strictEqual(debug.mode, 'mock');
  assert.strictEqual(requests.length, 3);
  const failure = debug.run();
  requests[3].reject(new Error());
  await failure;
  compare.ids = [3, 4];
  assert.match(content(compare.$options.render.call(compare)), /模拟决策.*调试失败.*模拟分支.*发布/s);
  assert.strictEqual(history[0].result, null);
  assert.strictEqual(requests.length, 4);
  for (let i = 0; i < 7; i++) {
    const pending = debug.run();
    finish('a', { selected_branch: 'deploy', is_mock: true });
    await pending;
  }
  assert.strictEqual(history.length, 10);
  assert.strictEqual(history[9].id, 2);

  const stale = debug.run();
  const old = requests[11];
  debug.gateway = { ...gateway, id: 'other' };
  await Vue.nextTick();
  assert.strictEqual(debug.history.length, 0);
  const pending = debug.run();
  old.reject(new Error());
  await stale;
  assert(debug.loading);
  assert.strictEqual(debug.error, '');
  finish('b', { selected_branch: 'deploy' });
  await pending;
  assert.strictEqual(debug.history[0].id, 1);
  assert.strictEqual(debug.history[0].error, '调试失败');
  assert.strictEqual(debug.result, null);
}

test().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
