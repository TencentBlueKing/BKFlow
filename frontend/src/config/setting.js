/**
* Tencent is pleased to support the open source community by making 蓝鲸智云PaaS平台社区版 (BlueKing PaaS Community
* Edition) available.
* Copyright (C) 2017 THL A29 Limited, a Tencent company. All rights reserved.
* Licensed under the MIT License (the "License"); you may not use this file except in compliance with the License.
* You may obtain a copy of the License at
* http://opensource.org/licenses/MIT
* Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on
* an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the
* specific language governing permissions and limitations under the License.
*/
import bus from '@/utils/bus.js';
import store from '@/store/index.js';
import i18n from '@/config/i18n/index.js';

/**
 * 兼容之前版本的标准插件配置项里的异步请求
 * @param {String} site_url
 * @param {Object} project
 */
export const setConfigContext = (siteUrl, project) => {
  $.context = {
    project: project || undefined,
    site_url: siteUrl,
    exec_env: '', // 'NODE_CONFIG'、'NODE_RETRY'、'NODE_EXEC_DETAIL'
    input_form: {
      inputs: undefined,
    },
    output_form: {
      outputs: undefined,
      state: undefined,
    },
    bk_plugin_api_host: {},
    get(attr) { // 获取 $.context 对象上属性
      return $.context[attr];
    },
    canSelectBiz() { // 是否可以选择业务
      return false;
    },
    getConstants() { // 获取流程模板下的全局变量
      return store.state.template.constants;
    },
    getOutput(key) { // 输出表单渲染-根据提供的 key 从节点的输出中获取相应的值，若不存在则返回 null
      const { outputs } = $.context.output_form;
      if (outputs && Array.isArray(outputs)) {
        const v = $.context.output_form.outputs.find(item => item.key === key);
        if (v) {
          return v.value;
        }
        return null;
      }
      return null;
    },
    getInput(key) { // 获取输入表单对应值
      if ($.context.input_form.inputs
        && Object.prototype.hasOwnProperty.call($.context.input_form.inputs, key)) {
        return $.context.input_form.inputs[key];
      }
      return null;
    },
    getNodeStatus() { // 输出表单渲染-获取当前节点的执行状态
      const { state } = $.context.output_form;
      if (state) {
        return state;
      }
      return null;
    },
  };
};

const pluginFormCredentialOrigins = new Set();

const addCredentialOrigin = (url) => {
  if (!url) return;
  try {
    pluginFormCredentialOrigins.add(new URL(url, window.location.href).origin);
  } catch (error) {
    // Ignore malformed optional plugin host values.
  }
};

const registerPluginFormCredentialOrigins = (formContext = {}) => {
  addCredentialOrigin(formContext.site_url);
  const hosts = formContext.bk_plugin_api_host;
  if (hosts && typeof hosts === 'object') {
    Object.values(hosts).forEach(addCredentialOrigin);
  } else {
    addCredentialOrigin(hosts);
  }
};

export const applyPluginFormContext = (formContext = {}, runtime = {}) => {
  setConfigContext(formContext.site_url || window.SITE_URL, formContext.project);
  [
    'biz_cc_id',
    'component',
    'variable',
    'template',
    'instance',
    'bk_plugin_api_host',
  ].forEach((key) => {
    if (Object.prototype.hasOwnProperty.call(formContext, key)) {
      $.context[key] = formContext[key];
    }
  });
  $.context.input_form.inputs = runtime.inputs;
  $.context.output_form.outputs = runtime.outputs;
  $.context.output_form.state = runtime.state;
  $.context.getBkBizId = () => $.context.biz_cc_id;
  $.context.getProjectId = () => $.context.project && $.context.project.id;
  registerPluginFormCredentialOrigins(formContext);
  setJqueryAjaxConfig();
};

let jqueryAjaxConfigRegistered = false;

/**
 * ajax全局设置
 */
// 在这里对ajax请求做一些统一公用处理
export function setJqueryAjaxConfig() {
  if (jqueryAjaxConfigRegistered) return;
  jqueryAjaxConfigRegistered = true;

  $(document).ajaxSuccess((event, xhr) => {
    if (xhr.responseJSON && xhr.responseJSON.result === false) {
      // 空间管理员权限不足：权限引导弹窗
      if (xhr.responseJSON.code === 'space_permission_denied') {
        bus.$emit('showErrorModal', 407);
      }
      bus.$emit('showErrMessage', { traceId: xhr.getResponseHeader('bkflow-engine-trace-id'), message: xhr.responseJSON.message, errorSource: 'result' });
    }
  });

  $(document).ajaxError((event, xhr) => {
    const code = xhr.status;
    switch (code) {
      case 400:
        bus.$emit('showErrMessage', { traceId: xhr.getResponseHeader('bkflow-engine-trace-id'), message: xhr.responseJSON.message });
        break;
      case 402: {
        // 功能开关
        const src = xhr.responseText;
        const ajaxContent = `<iframe name="403_iframe" frameborder="0" src="${src}" style="width:570px;height:400px;"></iframe>`;
        bus.$emit('showErrorModal', 'default', ajaxContent, i18n.t('提示'));
        break;
      }
      case 403:
        bus.$emit('showErrorModal', '403');
        break;
      case 405:
        bus.$emit('showErrorModal', '405', xhr.responseText);
        break;
      case 406:
        bus.$emit('showErrorModal', '406');
        break;
      case 500:
        bus.$emit('showErrorModal', '500', xhr.responseText);
        break;
    }
  });

  $.ajaxPrefilter((options) => {
    const { origin } = new URL(options.url, window.location.href);
    if (pluginFormCredentialOrigins.has(origin)) {
      options.xhrFields = {
        ...(options.xhrFields || {}),
        withCredentials: true,
      };
    }
  });
}
