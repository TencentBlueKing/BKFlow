const assert = require('assert');
const load = require('./helpers/loadSourceModule')();
const { updateDecisionPath } = load('components/canvas/ProcessCanvas/decisionPath.js');

function edge(id, source) {
  return {
    id,
    getSourceCellId: () => source,
    line: { stroke: id, strokeWidth: 2 },
    attr(value) {
      if (typeof value === 'string') return this.root?.['data-decision-hit'];
      Object.assign(this, value);
    },
  };
}

const start = edge('in', 'start');
const selected = edge('memory', 'ai');
const other = edge('disk', 'ai');
const exit = edge('out', 'task');
const ordinary = edge('branch', 'gateway');
const edges = [start, selected, other, exit, ordinary];
const graph = { getEdges: () => edges };
const info = { phase: 'routing', proposed_branch: 'memory', selected_flow_ids: ['memory'] };
const nodes = {
  start: { state: 'FINISHED' },
  ai: { state: 'FINISHED', ai_decision: info },
  task: { state: 'FINISHED' },
  gateway: { state: 'FINISHED' },
};
function refresh() {
  updateDecisionPath(graph, nodes, { ai: { ai_decision: {} }, gateway: { type: 'ExclusiveGateway' } });
  for (const item of edges) {
    assert.deepStrictEqual(item.line, { stroke: item.id, strokeWidth: 2 });
  }
  for (const item of [start, exit, ordinary]) assert.strictEqual(item.root, undefined);
}
refresh();
assert.strictEqual(selected.root['data-decision-hit'], 'false');
info.phase = 'routed';
refresh();
assert.strictEqual(selected.root['data-decision-hit'], 'true');
assert.strictEqual(other.root['data-decision-hit'], 'false');
info.selected_flow_ids = ['disk'];
refresh();
assert.strictEqual(selected.root['data-decision-hit'], 'false');
assert.strictEqual(other.root['data-decision-hit'], 'true');
nodes.ai.state = 'RUNNING';
refresh();
assert.strictEqual(other.root['data-decision-hit'], 'false');
