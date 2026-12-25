import store from '@/store/index.js';
import { fetchFlowDetail } from '@/views/template/TemplateEdit/flowEditApi.js';

// 旧任务地址只接受 iframe 接入方的显式选择，不随空间配置切换。
export function useIframeCanvas(isIframe, query) {
  return isIframe && query.useCanvasEditor === 'true';
}

/**
 * 获取查看流程的目标路由
 */
export async function getCanvasRoute(templateId, spaceId, query) {
  let sid = spaceId;
  if (!sid) {
    try {
      const detail = await fetchFlowDetail(templateId);
      sid = detail?.['space_id'];
    } catch (e) {
      console.warn(e);
    }
  }
  if (await store.dispatch('loadCanvasMode', sid) === 'new') {
    return { name: 'templateDetail', params: { templateId }, query };
  }
  return { name: 'templatePanel', params: { type: 'view', templateId }, query };
}

/**
 * 获取目标路由后直接跳转
 */
export async function jumpToCanvas(router, templateId, spaceId, query) {
  const route = await getCanvasRoute(templateId, spaceId, query);
  await router.push(route);
}

/**
 * 获取任务执行页路由
 */
export async function getTaskExecuteRoute(instanceId, spaceId, query) {
  await store.dispatch('loadCanvasMode', spaceId);
  return getTaskExecuteRouteSync(instanceId, spaceId, query);
}

export function getTaskExecuteRouteSync(instanceId, spaceId, query) {
  const enabled = store.state.canvasModeMap[spaceId] === 'new';
  return {
    name: enabled ? 'taskExecuteDetail' : 'taskExecute',
    params: { spaceId },
    query: { instanceId, ...query },
  };
}
