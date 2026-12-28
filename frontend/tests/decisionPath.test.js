const assert = require('assert');
const load = require('./helpers/loadSourceModule')();
const { updateDecisionPath } = load('components/canvas/ProcessCanvas/decisionPath.js');

function edge(id, source, target) {
  return {
    id,
    getSourceCellId: () => source,
    getTargetCellId: () => target,
    attr(value) {
      if (typeof value === 'string') return this.root?.['data-decision-hit'];
      Object.assign(this, value);
    },
  };
}

const start = edge('in', 'start', 'ai');
const selected = edge('memory', 'ai', 'task');
const other = edge('disk', 'ai', 'unused');
const exit = edge('out', 'task', 'end');
const graph = { getEdges: () => [start, selected, other, exit] };
const info = { phase: 'routing', proposed_branch: 'memory', selected_flow_ids: ['memory'] };
const nodes = {
  start: { state: 'FINISHED' },
  ai: { state: 'FINISHED', ai_decision: info },
  task: { state: 'FAILED' },
  unused: { state: 'CREATED' },
  end: { state: 'CREATED' },
};
const refresh = () => updateDecisionPath(graph, nodes, { ai: { ai_decision: {} } });
refresh();
assert.strictEqual(start.line.stroke, '#13a67c');
assert.strictEqual(selected.line.stroke, '#a9adb6');
info.phase = 'routed';
refresh();
assert.strictEqual(selected.root['data-decision-hit'], 'true');
assert.strictEqual(nodes.task.state, 'FAILED');
assert.strictEqual(exit.line.stroke, '#a9adb6');
nodes.task.state = 'FINISHED';
refresh();
assert.strictEqual(exit.line.stroke, '#a9adb6');
nodes.end.state = 'FINISHED';
info.selected_flow_ids = ['disk'];
refresh();
assert.strictEqual(exit.line.stroke, '#13a67c');
assert.strictEqual(selected.root['data-decision-hit'], 'false');
assert.strictEqual(other.line.stroke, '#13a67c');
nodes.ai.state = 'RUNNING';
refresh();
assert.strictEqual(other.line.stroke, '#a9adb6');
