// 只把 ai-decision 用作工具栏入口。画布的连接规则、序列化和执行仍按分支网关处理。
export function nodeType(type) {
  return type === 'ai-decision' ? 'exclusive-gateway' : type;
}

export const isDecision = node => node?.type === 'exclusive-gateway' && !!(node.payload || {}).ai_decision;

export function size(node) {
  return isDecision(node) ? { width: 240, height: 48 } : { width: 64, height: 64 };
}

export function createPayload(t) {
  return {
    name: t('AI 决策'),
    conditions: {},
    extraInfo: { parse_lang: 'boolrule' },
    ai_decision: {
      goal: '',
      context: [],
      branches: [
        { key: 'branch_1', name: `${t('分支')} 1`, when: '' },
        { key: 'branch_2', name: `${t('分支')} 2`, when: '' },
        { key: 'review', name: t('转人工') },
      ],
    },
  };
}

function placeholders(node, generate) {
  return node.payload.ai_decision.branches.flatMap((branch, i) => {
    const id = generate('node');
    return [
      {
        type: 'node.add',
        node: {
          id, type: 'placeholder', label: '',
          position: { x: node.position.x + 300, y: node.position.y + (i - 1) * 96 },
        },
      },
      {
        type: 'edge.add',
        edge: {
          id: generate('edge'),
          source: { nodeId: node.id, portId: ['top', 'right', 'bottom'][i] },
          target: { nodeId: id, portId: 'left' },
        },
      },
    ];
  });
}

// 先保留存量连线的分支，再为新连线分配空位。连线顺序变化不能改变决策结果。
function syncBranches(node, edges, previous, commands) {
  const { payload, id } = node;
  const free = new Map(payload.ai_decision.branches.map(b => [b.key, b]));
  const assigned = new Map();
  for (const edge of edges) {
    const key = (payload.conditions?.[edge.id] || previous?.conditions?.[edge.id] || {}).decision_key;
    if (free.has(key)) {
      assigned.set(edge.id, free.get(key));
      free.delete(key);
    }
  }
  const conditions = {};
  for (const edge of edges) {
    const branch = assigned.get(edge.id) || free.values().next().value;
    free.delete(branch.key);
    const label = edge.labels?.[0] || { id: `label-${edge.id}`, position: -84 };
    if (label.text !== branch.name || edge.payload?.isDefault) {
      commands.push({
        type: 'edge.update', edgeId: edge.id,
        patch: { labels: [{ ...label, text: branch.name }], payload: { ...edge.payload, isDefault: false } },
      });
    }
    conditions[edge.id] = {
      ...payload.conditions?.[edge.id],
      name: branch.name, decision_key: branch.key, tag: 'branch_condition',
      evaluate: (payload.extraInfo || {}).parse_lang === 'FEEL' ? '1 = 0' : '1 == 0',
    };
  }
  if (payload.defaultCondition || JSON.stringify(conditions) !== JSON.stringify(payload.conditions)) {
    commands.push({
      type: 'node.set-payload', nodeId: id, path: [],
      value: { ...payload, conditions, defaultCondition: undefined },
    });
  }
}

export function plugin(t) {
  return {
    name: 'ai-decision',
    priority: 60, // 在 SDK 的占位节点替换和普通网关补线之后执行，撤销时仍是同一条命令。
    transformCommand(envelope, preview, context) {
      if (!envelope.commands.some(c => /^(edge\.|node\.(add|update|set-payload|set-extensions))/.test(c.type))) {
        return envelope;
      }
      const current = context.flowModel.value;
      if (!envelope.commands.some(c => isDecision(c.node) || (c.value || {}).ai_decision)
        && !Object.values(current.nodes).some(isDecision)) return envelope;
      const model = preview.previewFlowModel(envelope.commands);
      const commands = [];
      for (const node of Object.values(model.nodes).filter(isDecision)) {
        if (node.extensions?.parentId) return { rejected: true, reason: t('循环体内不支持 AI 决策') };
        const old = current.nodes[node.id];
        const edges = Object.values(model.edges).filter(edge => edge.source.nodeId === node.id);
        if (!isDecision(old) && !edges.length && !node.payload.ai_decision.goal) {
          const additions = placeholders(node, context.idGenerator);
          commands.push(...additions);
          edges.push(...additions.filter(c => c.edge).map(c => c.edge));
        }
        if (edges.length > node.payload.ai_decision.branches.length) {
          return { rejected: true, reason: t('请先添加分支') };
        }
        syncBranches(node, edges, old?.payload, commands);
      }
      return commands.length ? { ...envelope, commands: [...envelope.commands, ...commands] } : envelope;
    },
  };
}

function emit(root, name, detail) {
  root.dispatchEvent(new CustomEvent(name, { detail, bubbles: true, composed: true }));
}

// 输出以来源字段标识，按原引用一次性替换，避免两个别名互换时互相覆盖。
function outputChanges(id, previous, constants) {
  const aliases = new Map();
  for (const [key, variable] of Object.entries(constants)) {
    const field = variable.source_info?.[id]?.[0];
    if (field) aliases.set(field, key);
  }
  const changes = new Map();
  for (const [key, variable] of Object.entries(previous)) {
    const field = variable.source_info?.[id]?.[0];
    if (field && aliases.get(field) !== key) changes.set(key, aliases.get(field));
  }
  return changes;
}

function updateReferences(model, changes) {
  if (!changes.size) return [];
  function replaceKey(key) {
    return changes.has(key) ? changes.get(key) : key;
  }
  const commands = [];
  for (const node of Object.values(model.nodes)) {
    if (!isDecision(node)) continue;
    const { context } = node.payload.ai_decision;
    if (!context?.some(key => changes.has(key))) continue;
    commands.push({
      type: 'node.set-payload', nodeId: node.id, path: ['ai_decision', 'context'],
      value: context.map(replaceKey).filter(Boolean),
    });
  }
  return commands;
}

// SDK 默认保留当前全局变量。撤销/重做仅恢复本次编辑所属的决策输出。
export function historyMeta(current, { snapshot, envelope }) {
  const id = envelope.decisionOutputNode;
  if (!id) return current.meta;
  const variables = { ...current.meta?.variables };
  for (const [key, variable] of Object.entries(variables)) {
    if (variable.source_info?.[id]) delete variables[key];
  }
  for (const [key, variable] of Object.entries(snapshot.meta?.variables || {})) {
    if (variable.source_info?.[id] && !variables[key]) variables[key] = variable;
  }
  return { ...current.meta, variables };
}

export function edit(root, editor, node, editable, serialize, generate) {
  const model = editor.flowModel.value;
  const tree = serialize(model);
  const { id } = node;
  emit(root, 'bkflow-decision-edit', {
    id, tree: JSON.parse(JSON.stringify(tree)), readonly: !editable,
    save(gate, constants) {
      if (!editable || editor.flowModel.value !== model || !root.isConnected) return false;
      const payload = { ...node.payload, name: gate.name, ai_decision: gate.ai_decision };
      const changes = outputChanges(id, tree.constants || {}, constants);
      const result = editor.executeCommand({
        decisionOutputNode: id,
        id: generate(), source: 'user:panel', label: gate.name, timestamp: Date.now(),
        commands: [
          { type: 'node.update', nodeId: id, patch: { label: gate.name } },
          { type: 'node.set-payload', nodeId: id, path: [], value: JSON.parse(JSON.stringify(payload)) },
          ...updateReferences(model, changes),
          { type: 'model.set-meta', path: ['variables'], value: JSON.parse(JSON.stringify(constants)) },
        ],
      });
      return result.status === 'applied';
    },
  });
}

export function executionPlugin(plugin, states, pipeline, decorateTarget, computed) {
  const gates = computed(() => pipeline.value?.gateways || {});
  const hasDecision = computed(() => Object.values(gates.value).some(gate => gate.ai_decision));
  return {
    ...plugin,
    decorateEdge(edge, context) {
      const target = states.value[edge.target.nodeId];
      const id = edge.source.nodeId;
      if (!(gates.value[id] || {}).ai_decision) {
        if (hasDecision.value && target?.status === 'CREATED') return;
        return plugin.decorateEdge(edge, context);
      }
      const source = states.value[id];
      const info = (source || {}).ai_decision;
      if (source?.status !== 'FINISHED' || info?.phase !== 'routed'
        || !Array.isArray(info.selected_flow_ids) || !info.selected_flow_ids.includes(edge.id)) return;
      return {
        ...decorateTarget(target),
        className: 'bkflow-decision-hit',
      };
    },
  };
}

export function inspect(root, id, pipeline, refresh) {
  emit(root, 'bkflow-decision-inspect', { id, pipeline: JSON.parse(JSON.stringify(pipeline)), refresh });
}

export function pollDelay(interval, states, pipeline, started) {
  if (started && Object.values(pipeline?.gateways || {}).some(gate => gate.ai_decision)) return 250;
  return Object.values(states).some(step => step.ai_decision?.phase === 'analyzing') ? 500 : interval;
}
