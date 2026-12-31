export function updateDecisionPath(graph, nodes, gateways) {
  if (!graph) return;
  graph.getEdges().forEach((edge) => {
    const sourceId = edge.getSourceCellId();
    if (!(gateways[sourceId] || {}).ai_decision) return;
    // 仅标记实际命中的决策分支标签，连线及普通节点沿用画布原有样式。
    const source = nodes[sourceId];
    const decision = (source || {}).ai_decision;
    const hit = source?.state === 'FINISHED' && decision?.phase === 'routed'
      && Array.isArray(decision.selected_flow_ids) && decision.selected_flow_ids.includes(edge.id);
    if (edge.attr('root/data-decision-hit') === String(hit)) return;
    edge.attr({ root: { 'data-decision-hit': String(hit) } });
  });
}
