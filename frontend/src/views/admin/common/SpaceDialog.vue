<template>
  <bk-dialog
    :value="isShow"
    theme="primary"
    :mask-close="false"
    header-position="left"
    :width="620"
    :esc-close="false"
    :show-footer="false"
    render-directive="if"
    :title="spaceFormData.id ? $t('编辑空间配置') : $t('新增空间配置')"
    @cancel="onCancel">
    <bk-form
      ref="spaceForm"
      :label-width="150"
      :model="spaceFormData">
      <template v-for="field in fields">
        <bk-form-item
          v-if="field.key !== 'id' || spaceFormData.id"
          :key="field.key"
          :label="field.label"
          :required="true"
          :rules="field.key === 'platform_url' ? rules.url: rules.required"
          :property="field.key">
          <bk-select
            v-if="field.choices"
            v-model="spaceFormData[field.key]">
            <bk-option
              v-for="option in field.choices"
              :id="option.value"
              :key="option.value"
              :name="option.text" />
          </bk-select>
          <bk-input
            v-else
            v-model="spaceFormData[field.key]"
            :disabled="field.key === 'id' || (field.key === 'app_code' && !!spaceFormData.id && spaceFormData.tenant_mode === 'global')"
            :maxlength="getMaxLength(field.key)"
            :show-word-limit="true"
            :placeholder="field.placeholder || ''" />
        </bk-form-item>
      </template>
      <template v-if="showTenantFields">
        <bk-form-item
          :label="$t('租户模式')"
          :required="true">
          <bk-select
            v-model="spaceFormData.tenant_mode"
            :disabled="!!spaceFormData.id || !canChooseGlobal">
            <bk-option
              id="single"
              :name="$t('单租户空间')" />
            <bk-option
              v-if="canChooseGlobal || spaceFormData.tenant_mode === 'global'"
              id="global"
              :name="$t('全租户空间')" />
          </bk-select>
        </bk-form-item>
        <bk-form-item
          :label="$t('租户 ID')"
          :required="true">
          <bk-input
            v-model="spaceFormData.tenant_id"
            :disabled="true" />
        </bk-form-item>
      </template>
      <bk-form-item>
        <bk-button
          theme="primary"
          :loading="editLoading"
          @click="onSubmit">
          {{ $t('提交') }}
        </bk-button>
        <bk-button
          ext-cls="mr5"
          theme="default"
          :disabled="editLoading"
          @click="onCancel">
          {{ $t('取消') }}
        </bk-button>
      </bk-form-item>
    </bk-form>
  </bk-dialog>
</template>
<script>
  import { mapActions, mapMutations } from 'vuex';
  import bus from '@/utils/bus.js';
  import i18n from '@/config/i18n/index.js';
  export default {
    name: 'SpaceDialog',
    props: {
      isShow: {
        type: Boolean,
        default: false,
      },
      fields: {
        type: Array,
        default: () => ([
          {
            key: 'name',
            label: i18n.t('空间名称'),
          },
          {
            key: 'app_code',
            label: 'APP Code',
            placeholder: i18n.t('仅支持您是开发者的 app_code'),
          },
          {
            key: 'desc',
            label: i18n.t('空间描述'),
          },
          {
            key: 'platform_url',
            label: i18n.t('平台提供服务的地址'),
            placeholder: i18n.t('请提供以 https:// 或 http:// 开头的服务地址'),
          },
        ]),
      },
      spaceInfo: {
        type: Object,
        default: () => ({}),
      },
    },
    data() {
      return {
        spaceFormData: {},
        rules: {
          required: [
            {
              required: true,
              message: i18n.t('必填项'),
              trigger: 'blur',
            },
          ],
          url: [
            {
              required: true,
              message: i18n.t('必填项'),
              trigger: 'blur',
            },
            {
              validator: val => /^(https?:\/\/)/.test(val),
              message: i18n.t('请提供以 https:// 或 http:// 开头的服务地址'),
              trigger: 'blur',
            },
          ],
        },
        editLoading: false,
      };
    },
    computed: {
      isMultiTenant() {
        return typeof window !== 'undefined' && window.ENABLE_MULTI_TENANT_MODE === true;
      },
      canChooseGlobal() {
        return this.isMultiTenant
          && window.TENANT_ID === 'system'
          && window.ENABLE_GLOBAL_TENANT_SPACE_CREATE === true;
      },
      showTenantFields() {
        return this.isMultiTenant && (this.canChooseGlobal || !!this.spaceFormData.id);
      },
    },
    watch: {
      isShow: {
        handler(val) {
          if (val) {
            this.spaceFormData = this.fields.reduce((acc, cur) => {
              acc[cur.key] = this.spaceInfo[cur.key] || '';
              return acc;
            }, {});
            if (this.isMultiTenant) {
              this.spaceFormData.tenant_mode = this.spaceFormData.id
                ? (this.spaceInfo.tenant_mode || 'single')
                : 'single';
              this.spaceFormData.tenant_id = this.spaceFormData.id
                ? (this.spaceInfo.tenant_id || '')
                : (window.TENANT_ID || '');
            }
          }
        },
        immediate: true,
      },
    },
    methods: {
      ...mapActions('system/', [
        'updateSpaceConfig',
      ]),
      ...mapMutations([
        'setSpaceId',
      ]),
      async onSubmit() {
        this.$refs.spaceForm.validate().then(async (validator) => {
          if (!validator) return;

          try {
            this.editLoading = true;
            const resp = await this.updateSpaceConfig(this.spaceFormData);
            if (resp.result === false) return;
            this.$emit('close', resp.data.id);
            this.setSpaceId(resp.data.id);
            bus.$emit('updateSpaceList');
            this.$bkMessage({
              message: this.spaceFormData.id ? this.$t('修改成功！') : this.$t('新增成功！'),
              theme: 'success',
            });
          } catch (error) {
            console.warn(error);
          } finally {
            this.editLoading = false;
          }
        });
      },
      getMaxLength(key) {
        let length = ['name', 'app_code'].includes(key) ? 32 : '';
        length = key === 'desc' ? 128 : length;
        length = key === 'platform_url' ? 265 : length;
        return length;
      },
      onCancel() {
        this.$emit('close');
      },
    },
  };
</script>
<style lang="scss">

</style>
