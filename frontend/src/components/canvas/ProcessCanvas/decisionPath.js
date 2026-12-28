export function updateDecisionPath(graph, nodes, gateways) {
  if (!graph) return;
  graph.getEdges().forEach((edge) => {
    const sourceId = edge.getSourceCellId();
    const source = nodes[sourceId];
    const target = nodes[edge.getTargetCellId()];
    const gate = gateways[sourceId];
    // 决策出口只认引擎完成选路后的命中记录，共用下游节点的状态不能证明走过这条边。
    const decision = (source || {}).ai_decision;
    const hit = gate && gate.ai_decision
      ? decision?.phase === 'routed' && Array.isArray(decision.selected_flow_ids)
        && decision.selected_flow_ids.includes(edge.id)
      : target?.state && !['CREATED', 'READY'].includes(target.state);
    const executed = source?.state === 'FINISHED' && !!hit;
    if (edge.attr('root/data-decision-hit') === String(executed)) return;
    edge.attr({
      root: { 'data-decision-hit': String(executed) },
      line: { stroke: executed ? '#13a67c' : '#a9adb6', strokeWidth: executed ? 3 : 2 },
    });
  });
}
