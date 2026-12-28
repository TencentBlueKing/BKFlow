import i18n from '@/config/i18n/index.js';
// 待插件目录后端合入并完成初始化后再开放空间插件管理。
export const PLUGIN_CATALOG_ENABLED = false;

// 运营统计菜单项
const STATISTICS_MENU = {
  name: i18n.t('运营统计'),
  icon: 'common-icon-sys-monitor',
  id: 'statistics',
  disabled: false,
};
// 根据 BKVISION_MAIN_JS_SRC_URL 判断是否显示运营统计
const getStatisticsMenu = () => {
  if (window.BKVISION_MAIN_JS_SRC_URL) {
    return [STATISTICS_MENU];
  }
  return [];
};

export const SPACE_LIST = [
  {
    name: i18n.t('流程'),
    icon: 'common-icon-flow-menu',
    id: 'template',
    disabled: false,
    subRoutes: ['templatePanel', 'templateMock'],
  },
  {
    name: i18n.t('任务'),
    icon: 'common-icon-task-menu',
    id: 'task',
    disabled: false,
    subRoutes: ['taskExecute', 'EnginePanel'],
  },
  {
    name: i18n.t('调试任务'),
    icon: 'common-icon-mock-menu',
    id: 'mockTask',
    disabled: false,
  },
  {
    name: i18n.t('决策表'),
    icon: 'common-icon-decision-menu',
    id: 'decisionTable',
    disabled: false,
    subRoutes: ['decisionEdit'],
  },
  {
    name: i18n.t('空间配置'),
    icon: 'common-icon-bkflow-setting',
    id: 'config',
    disabled: false,
  },
  {
    name: i18n.t('插件管理'),
    icon: 'common-icon-module',
    id: 'pluginManage',
    disabled: false,
  },
  {
    name: i18n.t('凭证管理'),
    icon: 'common-icon-credential',
    id: 'credential',
    disabled: false,
  },
  ...getStatisticsMenu(),
  {
    name: i18n.t('标签管理'),
    icon: 'common-icon-credential',
    id: 'labelManage',
    disabled: false,
  },
].filter(item => PLUGIN_CATALOG_ENABLED || item.id !== 'pluginManage');

export const MODULES_LIST = [
  {
    name: i18n.t('空间配置'),
    icon: 'common-icon-space',
    id: 'space',
    disabled: false,
  },
  {
    name: i18n.t('模块配置'),
    icon: 'common-icon-module',
    id: 'module',
    disabled: false,
  },
  ...getStatisticsMenu(),
];

export const PLUGIN_LIST = [
  {
    name: i18n.t('蓝鲸插件'),
    icon: 'common-icon-module',
    id: 'plugin',
    disabled: false,
  },
];

export const ROUTE_LIST_MAP = {
  spaceAdmin: SPACE_LIST,
  systemAdmin: MODULES_LIST,
  pluginAdmin: PLUGIN_LIST,
};

export const routeNameMap = {
  spaceAdmin: 'space-manager',
  systemAdmin: 'system-manager',
  pluginAdmin: 'plugin-manager',
};
