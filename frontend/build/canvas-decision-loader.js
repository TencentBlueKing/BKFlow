// SDK 1.2.0 的 Vue3 island 没有网关扩展入口。仅在打包时接入，升级 SDK 时必须复核契约。
module.exports = function extendCanvas(source) {
  const hook = (anchor, replacement) => {
    if (source.indexOf(anchor) < 0 || source.indexOf(anchor) !== source.lastIndexOf(anchor)) {
      throw new Error(`Canvas SDK 1.2.0 hook changed: ${anchor}`);
    }
    source = source.replace(anchor, () => replacement);
  };
  const before = (anchor, code) => hook(anchor, code + anchor);
  const after = (anchor, code) => hook(anchor, anchor + code);

  // SDK 撤销和重做保留非决策变量，决策输出随节点编辑一起回滚。
  for (const stack of ['r', 'l']) {
    const anchor = `${stack}.push({ snapshot: n.value, envelope: b.envelope });\n    const S = t?.preserveMetaOnUndoRedo ? { ...b.snapshot, meta: n.value.meta }`;
    hook(anchor, anchor.replace('meta: n.value.meta', 'meta: decision.historyMeta(n.value, b)'));
  }
  // 复用 SDK 的单个轮询定时器、可见性和终态判断。
  before('function D(P) {\n    w(P) && (A(), !(p?.hidden || e9(l.value))', 'let started = false; ');
  hook('g = null, C(P, e.taskId.value);\n    }, d)));',
    'g = null, C(P, e.taskId.value); }, decision.pollDelay(d, n.value, a.value, started)))); started = false;');
  hook('async function _() {\n    A(), await C(f, e.taskId.value);',
    'async function _(action) { started = action === "execute"; A(), await C(f, e.taskId.value);');
  hook('await e.refreshStates();', 'await e.refreshStates(l);');
  after('gatewayType: t.type,', ' ...t.ai_decision ? { ai_decision: t.ai_decision } : {},');
  before('return n !== "ConvergeGateway" &&', 'if (a.ai_decision) i.ai_decision = a.ai_decision; ');
  before('type: "exclusive-gateway",\n      label: y("分支网关")',
    'type: "ai-decision", label: y("AI 决策"), icon: "bkflow-decision-icon" }, { ');
  before('{ id: "branchgateway", name: y("分支网关"), icon: n.branchgateway }',
    '{ id: "ai-decision", name: y("AI 决策"), icon: "bkflow-decision-icon" }, ');
  hook('return Pe?.extensions?.parentId ? ["subflow", "SubCanvas"]',
    'return Pe?.extensions?.parentId ? ["subflow", "SubCanvas", "ai-decision"]');
  after('function P(Pe, lt) {', 'if (Pe === "ai-decision") return decision.createPayload(y);');
  // 原生拖入、快捷添加和替换占位节点都要在创建前转回 SDK 的分支网关类型。
  hook('type: Je,\n              position: { x: 0, y: 0 },\n              label: Je === "SubCanvas"',
    'type: decision.nodeType(Je), position: { x: 0, y: 0 }, label: Je === "SubCanvas"');
  hook('type: lt,\n            position: Le,\n            label: Je.name',
    'type: decision.nodeType(lt), position: Le, label: Je.name');
  hook('type: lt,\n        position: { x: 0, y: 0 },\n        label: Je.name',
    'type: decision.nodeType(lt), position: { x: 0, y: 0 }, label: Je.name');
  hook('"exclusive-gateway": {\n        component: A0,\n        getSize: () => ({ width: 64, height: 64 })',
    '"exclusive-gateway": { component: A0, getSize: decision.size');
  hook('return (f, m) => (x(), T("div", {\n      class: oe(["bkflow-node bkflow-gateway-node"',
    'return (f, m) => decision.isDecision(n.value) ? Q(Rce) : (x(), T("div", { class: oe(["bkflow-node bkflow-gateway-node"');
  // 快捷创建按源节点实际宽度定位，避免将决策卡片按普通网关计算。
  hook('const Be = Le.size ?? be(Le.type);',
    'const Be = Le.size ?? (decision.isDecision(Le) ? decision.size(Le) : be(Le.type));');
  // 仅借用 SDK 任务卡片的渲染，网关数据、连线和命令仍由网关组件处理。
  before('!!t.value.payload?.component?.code), l = L(() => String(t.value.id', 'decision.isDecision(t.value) || ');
  before('t.value.label || t.value.payload?.name || ""), i = L(() => t.value.payload?.stageName',
    'decision.isDecision(t.value) ? t.value.payload.name || y("AI 决策") : ');
  before('t.value.payload?.stageName || t.value.payload?.component?.name || "" || "--"',
    'decision.isDecision(t.value) ? t.value.payload.ai_decision.goal || y("请配置决策目标") : ');
  before('sce(t.value)), k = L(() => t.value.payload?.errorIgnorable',
    'decision.isDecision(t.value) ? { iconClass: "bkflow-decision-icon" } : ');
  after('function Fde(e, t) {', 'if (decision.isDecision(e)) return [];');
  after('Qde(),\n        ...r.additionalPlugins', ', decision.plugin(y)');
  before('if (Le.type !== "task" && Le.type !== "subflow" && Le.type !== "SubCanvas") return;',
    'if (decision.isDecision(Le)) return decision.edit(r.value.$el, lt, Le, k.value, wl, nn);');
  before('const ht = Je.payload ?? {}, Et = ht.conditions ?? {}',
    'if (decision.isDecision(Je)) { de({nodeId: Je.id}); return true; } ');
  // SDK 默认按下游状态推断路径，AI 决策出口必须使用实际选路记录。
  hook('Zbe(B)', 'decision.executionPlugin(Zbe(B), B, _, Q6, L)');
  // 执行页禁止走普通网关的跳过操作，节点与条件详情统一展示决策记录。
  before('const k = CD(m, f), w = aM(g, k);', 'if (m?.gateways?.[f]?.ai_decision) return r(); ');
  before('d.value = re, p.value = !1, W.open(re), Ae(',
    'const id = re.nodeId ?? re.gatewayId; if (_.value?.gateways?.[id]?.ai_decision) return decision.inspect(s.value.$el, id, _.value, w.refreshStates); ');
  before('const xe = _.value?.activities?.[re.nodeId], Ce = Ri(xe)?.code;',
    'if (_.value?.gateways?.[re.nodeId]?.ai_decision) return decision.inspect(s.value.$el, re.nodeId, _.value, w.refreshStates);');
  return "import * as decision from '@/views/template/TemplateEdit/canvasDecision';\n" + source;
};
