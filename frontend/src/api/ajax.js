/**
 * @file ajax 封装
 */

import Vue from 'vue';
import axios from 'axios';
import i18n from '@/config/i18n/index.js';
import bus from '@/utils/bus.js';
import store from '@/store/index.js';
import { showLoginModal } from '@blueking/login-modal';
import { generateTraceId } from '@/utils/uuid.js';

axios.defaults.baseURL = window.SITE_URL;
axios.defaults.xsrfCookieName = `${window.APP_CODE}_csrftoken`;
axios.defaults.xsrfHeaderName = 'X-CSRFToken';
axios.defaults.withCredentials = true;
axios.defaults.headers.common['X-Requested-With'] = 'XMLHttpRequest';

const formatBusinessError = (response) => {
  const formatter = response.config && response.config.businessErrorFormatter;
  return typeof formatter === 'function' ? formatter(response) : undefined;
};

axios.interceptors.request.use(
  (config) => {
    config.headers['Bkflow-TOKEN'] = store.state.token || '';
    config.headers.TRACEPARENT = generateTraceId();
    return config;
  },
  error => Promise.reject(error)
);

// 拦截器：在这里对ajax请求做一些统一公用处理
axios.interceptors.response.use(
  (response) => {
    if (Object.prototype.hasOwnProperty.call(response.data, 'result') && !response.data.result) {
      // 空间管理员权限不足：权限引导弹窗
      if (response.data.code === 'space_permission_denied') {
        bus.$emit('showErrorModal', 407);
      }
      const formatted = formatBusinessError(response);
      const info = formatted === null
        ? null
        : {
          message: response.data.message || response.data,
          traceId: response.headers['bkflow-engine-trace-id'],
          errorSource: 'result',
          ...(formatted || {}),
        };
      if (info && !response.config.url.includes('template/admin/batch_delete/')) {
        bus.$emit('showErrMessage', info);
      }
    }
    return response;
  },
  (error) => {
    // 取消接口请求
    if (error.message === 'cancelled') {
      console.warn('cancelled');
      return Promise.reject(error);
    }

    const { response } = error;
    // 代理失败 / 断网等无 HTTP response 时，避免后续读 response.data 抛错且无提示
    if (!response) {
      bus.$emit('showErrMessage', {
        message: error.message || i18n.t('接口请求失败'),
      });
      return Promise.reject(error);
    }
    const formatted = formatBusinessError(response);
    if (formatted !== undefined) {
      response.businessErrorHandled = true;
      if (formatted) {
        bus.$emit('showErrMessage', {
          traceId: response.headers['bkflow-engine-trace-id'],
          ...formatted,
        });
      }
      return Promise.reject(response);
    }
    if (response.data && response.data.message) {
      response.data.msg = response.data.message;
    }
    if (response.data && response.data.responseText) {
      response.data.msg = response.data.responseText;
    }

    switch (response.status) {
      case 400: {
        const msg = response.data.error || response.data.msg || response.data.msg.error;
        const errorInfo = {
          traceId: response.headers['bkflow-engine-trace-id'],
          message: msg,
        };
        bus.$emit('showErrMessage', errorInfo);
        break;
      }
      case 401: {
        const { data } = response;
        if (data.has_plain && !window.loginWindow) {
          // 退出登录接口不打开登录弹框
          if (response.config.url.indexOf('/logout') === -1) {
            const successUrl = `${window.location.origin}${window.SITE_URL}static/bkflow/login_success.html`;
            let [loginUrl] = data.login_url.split('?');
            loginUrl = `${loginUrl}?c_url=${encodeURIComponent(successUrl)}`;

            showLoginModal({ loginUrl });
          }
        }
        break;
      }
      case 403:
        bus.$emit('showErrorModal', 403);
        break;
      case 500:
        bus.$emit('showErrorModal', response.status, response.data.responseText);
        break;
    }
    if (!response.data) {
      const msg = i18n.t('接口数据返回为空');
      console.warn(i18n.t('接口异常，'), i18n.t('HTTP状态码：'), response.status);
      console.error(msg);
      response.data = {
        code: response.status,
        msg,
      };
    } else {
      const msg = response.data;
      response.data = {
        code: response.status,
        msg,
      };
    }
    return Promise.reject(response);
  }

);

Vue.prototype.$http = axios;

export default axios;
