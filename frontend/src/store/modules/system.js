/**
 * @file enginePanel store
 */
import axios from 'axios';

export default {
  namespaced: true,
  state: {},
  mutations: {},
  actions: {
    getSystemModuleData({}, data = {}) {
      return axios.get('api/admin/module_info/', {
        params: { ...data },
      }).then(response => response.data);
    },
    updateSystemModule({}, data) {
      let url = 'api/admin/module_info/';
      let method = 'post';
      if (data.id) {
        url = `${url}${data.id}/`;
        method = 'patch';
      }

      return axios[method](url, data).then(response => response.data);
    },
    deleteSystemModule({}, data) {
      return axios.delete(`api/admin/module_info/${data.id}/`).then(response => response.data);
    },
    getSystemModuleMeta({}) {
      return axios.get('api/admin/module_info/get_meta/').then(response => response.data);
    },
    getSpaceMeta() {
      return axios.get('api/space/get_meta/').then(response => response.data);
    },
    updateSpaceConfig({}, data) {
      let url = 'api/space/';
      let method = 'post';
      if (data.id) {
        url = `${url}${data.id}/`;
        method = 'patch';
      }
      const params = {
        ...data,
        ...(window.ENABLE_MULTI_TENANT_MODE === true && !data.id ? { tenant_id: window.TENANT_ID } : {}),
      };
      if (data.id) {
        if (params.tenant_mode === 'global') delete params.app_code;
        delete params.tenant_id;
        delete params.tenant_mode;
      }
      return axios[method](url, params).then(response => response.data);
    },
  },
};

