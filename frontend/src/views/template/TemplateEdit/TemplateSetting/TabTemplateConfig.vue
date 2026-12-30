/** * Tencent is pleased to support the open source community by making
蓝鲸智云PaaS平台社区版 (BlueKing PaaS Community * Edition) available. *
Copyright (C) 2017 THL A29 Limited, a Tencent company. All rights reserved. *
Licensed under the MIT License (the "License"); you may not use this file except
in compliance with the License. * You may obtain a copy of the License at *
http://opensource.org/licenses/MIT * Unless required by applicable law or agreed
to in writing, software distributed under the License is distributed on * an "AS
IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or
implied. See the License for the * specific language governing permissions and
limitations under the License. */
<template>
  <bk-sideslider
    :title="$t('基础信息')"
    :is-show="true"
    :width="800"
    :quick-close="true"
    :before-close="beforeClose">
    <div
      slot="content"
      class="config-wrapper">
      <bk-form
        ref="configForm"
        class="form-area"
        :model="formData"
        :label-width="140"
        :rules="rules">
        <section class="form-section">
          <h4>{{ $t("基础") }}</h4>
          <bk-form-item
            :property="'name'"
            :label="$t('流程名称')"
            :required="true"
            data-test-id="tabTemplateConfig_form_name">
            <bk-input
              ref="nameInput"
              v-model.trim="formData.name"
              :readonly="isViewMode"
              :placeholder="$t('请输入流程模板名称')"
              :maxlength="stringLength.TEMPLATE_NAME_MAX_LENGTH"
              :show-word-limit="true" />
          </bk-form-item>
          <bk-form-item
            :label="$t('标签')"
            data-test-id="tabTemplateConfig_form_label">
            <label-cascade
              :value="formData.template_labels"
              :is-view-mode="isViewMode"
              scope="template"
              @confirm="onSelectLabel">
              <template #trigger="{ list, isShow }">
                <div
                  :class="[
                    'cascade-trigger',
                    { focus: isShow },
                  ]">
                  <div class="label-list">
                    <div
                      v-for="label in list"
                      :key="label.id"
                      class="label-item"
                      :style="{
                        'background-color': label.color,
                      }">
                      {{ label.full_path }}
                      <bk-icon
                        class="delete-icon"
                        type="close"
                        @click="
                          handleDeleteLabel(label.id)
                        " />
                    </div>
                  </div>
                  <bk-icon
                    :class="[
                      'angle-icon',
                      { 'is-show': isShow },
                    ]"
                    type="angle-down" />
                </div>
              </template>
            </label-cascade>
          </bk-form-item>
          <!-- <bk-form-item v-if="!common" :label="$t('标签')" data-test-id="tabTemplateConfig_form_label">
            <bk-select
              :key="templateLabels.length"
              v-model="formData.labels"
              ext-popover-cls="label-select-popover"
              :display-tag="true"
              :multiple="true"
              searchable
              :popover-options="{
                onHide: () => !labelDialogShow
              }"
              :disabled="isViewMode">
              <div class="label-select-content" v-bkloading="{ isLoading: templateLabelLoading }">
                <bk-option
                  v-for="(item, index) in templateLabels"
                  :key="index"
                  :id="item.id"
                  :name="item.name">
                  <div class="label-select-option">
                    <span
                      class="label-select-color"
                      :style="{ background: item.color }">
                    </span>
                    <span>{{item.name}}</span>
                    <i class="bk-option-icon bk-icon icon-check-1"></i>
                  </div>
                </bk-option>
              </div>
              <div slot="extension" class="label-select-extension">
                <div
                  class="add-label"
                  data-test-id="tabTemplateConfig_form_editLabel"
                  v-cursor="{ active: !hasPermission(['project_edit'], authActions) }"
                  @click="onEditLabel">
                  <i class="bk-icon icon-plus-circle"></i>
                  <span>{{ $t('新建标签') }}</span>
                </div>
                <div
                  class="label-manage"
                  data-test-id="tabTemplateConfig_form_LabelManage"
                  v-cursor="{ active: !hasPermission(['project_view'], authActions) }"
                  @click="onManageLabel">
                  <i class="common-icon-label"></i>
                  <span>{{ $t('标签管理') }}</span>
                </div>
                <div
                  class="refresh-label"
                  data-test-id="process_list__refreshLabel"
                  @click="$emit('updateTemplateLabelList')">
                  <i class="bk-icon icon-right-turn-line"></i>
                </div>
              </div>
            </bk-select>
          </bk-form-item> -->
          <!-- <bk-form-item property="category" :label="$t('分类')" data-test-id="tabTemplateConfig_form_category">
            <bk-select
              v-model="formData.category"
              class="category-select"
              :clearable="false"
              :disabled="isViewMode">
              <bk-option
                v-for="(item, index) in taskCategories"
                :key="index"
                :id="item.id"
                :data-test-id="`tabTemplateConfig_form_category${item.id}`"
                :name="item.name">
              </bk-option>
            </bk-select>
            <i
              v-if="!common"
              class="common-icon-info category-tips"
              v-bk-tooltips="{
                content: $t('模板分类即将下线，建议使用标签'),
                placement: 'bottom',
                theme: 'light',
                showOnInit: true
              }">
            </i>
          </bk-form-item> -->
        </section>
        <section
          v-if="common || $route.params.type !== 'clone'"
          class="form-section">
          <h4>
            <span>{{ $t("通知") }}</span>
            <span class="tip-desc">{{
              $t("选择通知方式后，将默认通知到任务执行人")
            }}</span>
          </h4>
          <NotifyTypeConfig
            :label-width="140"
            :notify-type="formData.notifyType"
            :notify-type-list="[{ text: $t('任务状态') }]"
            :receiver="formData.notifyReceiver"
            :project_id="projectId"
            :common="common"
            :is-view-mode="isViewMode"
            @change="onSelectNotifyConfig" />
        </section>
        <section
          v-if="common || $route.params.type !== 'clone'"
          class="form-section">
          <h4>
            <span>{{ $t("触发器") }}</span>
            <span class="tip-desc">{{
              $t("可以通过配置触发器来执行流程任务")
            }}</span>
          </h4>
          <TimedTriggerConfig
            :is-view-mode="isViewMode"
            :triggers="formData.triggers"
            :template-id="templateId"
            :is-allow-set-multiple-trigger="
              isAllowSetMultipleTrigger
            "
            @change="onTriggerConfigChange" />
        </section>
        <section
          v-if="common || $route.params.type !== 'clone'"
          class="form-section http-callback-section">
          <h4>
            <span>{{ $t('HTTP回调') }}</span>
            <span class="tip-desc">{{ $t('支持在流程结束（成功或失败）后，把任务输出的内容和执行结果作为参数调用回调接口') }}</span>
          </h4>
          <HttpCallbackConfig
            ref="httpCallbackForm"
            :webhook-data="formData.webhookConfigs"
            :enable-webhook="enableWebhook"
            :is-view-mode="isViewMode"
            @change="onHttpCallbackChange" />
        </section>
        <section class="form-section">
          <h4>{{ $t("其他") }}</h4>
          <!-- <bk-form-item v-if="!common" :label="$t('执行代理人')" data-test-id="tabTemplateConfig_form_executorProxy">
            <member-select
              :multiple="false"
              :disabled="isViewMode"
              :placeholder="proxyPlaceholder"
              :value="formData.executorProxy"
              @change="formData.executorProxy = $event">
            </member-select>
            <div class="executor-proxy-desc">
              {{ $t('推荐留空使用') }}
              <span
                :class="{ 'project-management': authActions && authActions.length, 'disabled': isViewMode }"
                @click="jumpProjectManagement">
                {{ $t('项目执行代理人设置') }}
              </span>
              {{ $t('以便统一管理，也可单独配置流程执行代理人覆盖项目的设置') }}
            </div>
          </bk-form-item> -->
          <bk-form-item
            property="notifyType"
            :label="$t('备注')"
            data-test-id="tabTemplateConfig_form_notifyType">
            <bk-input
              v-model.trim="formData.description"
              type="textarea"
              :readonly="isViewMode"
              :rows="5"
              :placeholder="$t('请输入流程模板备注信息')" />
          </bk-form-item>
          <!-- <bk-form-item
            property="defaultFlowType"
            :label="$t('任务类型偏好')"
            data-test-id="tabTemplateConfig_form_defaultFlowType">
            <bk-select v-model="formData.defaultFlowType" :clearable="false" :disabled="isViewMode">
              <bk-option id="common" :name="$t('默认任务')"></bk-option>
              <bk-option id="common_func" :name="$t('职能化任务')"></bk-option>
            </bk-select>
          </bk-form-item> -->
        </section>
      </bk-form>
      <div class="btn-wrap">
        <bk-button
          v-if="!isViewMode"
          class="save-btn"
          theme="primary"
          data-test-id="tabTemplateConfig_form_saveBtn"
          @click="onSaveConfig">
          {{ $t("确定") }}
        </bk-button>
        <bk-button
          theme="default"
          data-test-id="tabTemplateConfig_form_cancelBtn"
          @click="closeTab">
          {{ isViewMode ? $t("关闭") : $t("取消") }}
        </bk-button>
      </div>
      <!-- <bk-dialog
        width="600"
        ext-cls="common-dialog label-dialog"
        header-position="left"
        render-directive="if"
        :mask-close="false"
        :auto-close="false"
        :title="$t('新建标签')"
        :loading="labelLoading"
        :value="labelDialogShow"
        @confirm="editLabelConfirm"
        @cancel="labelDialogShow = false">
        <bk-form ref="labelForm" :model="labelDetail" :rules="labelRules">
          <bk-form-item property="name" :label="$t('标签名称')" :required="true">
            <bk-input v-model="labelDetail.name"></bk-input>
          </bk-form-item>
          <bk-form-item property="color" :label="$t('标签颜色')" :required="true">
            <bk-dropdown-menu
              ref="dropdown"
              trigger="click"
              class="color-dropdown"
              @show="colorDropdownShow = true"
              @hide="colorDropdownShow = false">
              <div class="dropdown-trigger-btn" slot="dropdown-trigger">
                <span class="color-block" :style="{ background: labelDetail.color }"></span>
                <i :class="['bk-icon icon-angle-down',{ 'icon-flip': colorDropdownShow }]"></i>
              </div>
              <div class="color-list" slot="dropdown-content">
                <div class="tip">{{ $t('选择颜色') }}</div>
                <div>
                  <span
                    v-for="color in colorList"
                    :key="color"
                    class="color-item color-block"
                    :style="{ background: color }"
                    @click="labelDetail.color = color">
                  </span>
                </div>
              </div>
            </bk-dropdown-menu>
          </bk-form-item>
          <bk-form-item :label="$t('标签描述')">
            <bk-input type="textarea" v-model="labelDetail.description"></bk-input>
          </bk-form-item>
        </bk-form>
      </bk-dialog> -->
    </div>
  </bk-sideslider>
</template>

<script>
import { mapState, mapMutations, mapActions } from 'vuex';
// import MemberSelect from '@/components/common/Individualization/MemberSelect.vue'
import tools from '@/utils/tools.js';
import {
    NAME_REG,
    STRING_LENGTH,
    TASK_CATEGORIES,
    LABEL_COLOR_LIST,
} from '@/constants/index.js';
import i18n from '@/config/i18n/index.js';
import NotifyTypeConfig from './NotifyTypeConfig.vue';
import permission from '@/mixins/permission.js';
import TimedTriggerConfig from './TimedTriggerConfig.vue';
import HttpCallbackConfig from './HttpCallbackConfig.vue';
import LabelCascade from '../../../admin/Space/common/LabelCascade.vue';

export default {
    name: 'TabTemplateConfig',
    components: {
        // MemberSelect,
        NotifyTypeConfig,
        TimedTriggerConfig,
        HttpCallbackConfig,
        LabelCascade,
    },
    mixins: [permission],
    props: {
        projectInfoLoading: Boolean,
        templateLabelLoading: Boolean,
        isShow: Boolean,
        common: {
            type: [String, Number],
            default: '',
        },
        isViewMode: Boolean,
    },
    data() {
        const {
            name,
            category,
            notify_type: notifyType,
            notify_receivers: notifyReceivers = {},
            description,
            executor_proxy: execProxy,
            template_labels,
            default_flow_type,
            triggers,
            webhook_configs: webhookConfigs,
            enable_webhook: enableWebhook,
        } = this.$store.state.template;

        return {
          formData: {
              name,
              category,
              description,
              executorProxy: execProxy ? [execProxy] : [],
              receiverGroup: [],
              notifyReceiver: notifyReceivers.more_receiver
                  ? notifyReceivers.more_receiver.split(',')
                  : [],
              notifyType: notifyType
                  ? [notifyType.success.slice(0), notifyType.fail.slice(0)]
                  : [],
              template_labels,
              defaultFlowType: default_flow_type,
              triggers,
              webhookConfigs: tools.deepClone(webhookConfigs),
          },
          enableWebhook,
          stringLength: STRING_LENGTH,
          rules: {
              name: [
                  {
                      required: true,
                      message: i18n.t('必填项'),
                      trigger: 'blur',
                  },
                  {
                      max: STRING_LENGTH.TEMPLATE_NAME_MAX_LENGTH,
                      message:
                          i18n.t('流程名称长度不能超过')
                          + STRING_LENGTH.TEMPLATE_NAME_MAX_LENGTH
                          + i18n.t('个字符'),
                      trigger: 'blur',
                  },
                  {
                      regex: NAME_REG,
                      message: `${i18n.t('流程名称不能包含')}'‘"”$&<>${i18n.t('非法字符')}`,
                      trigger: 'blur',
                  },
              ],
          },
          taskCategories: TASK_CATEGORIES,
          labelDialogShow: false,
          labelRules: {
              color: [
                  {
                      required: true,
                      message: i18n.t('必填项'),
                      trigger: 'blur',
                  },
              ],
              name: [
                  {
                      required: true,
                      message: i18n.t('必填项'),
                      trigger: 'blur',
                  },
                  {
                      max: 50,
                      message:
                          i18n.t('标签名称不能超过') + 50 + i18n.t('个字符'),
                      trigger: 'blur',
                  },
                  {
                      validator: val => this.templateLabels.every(label => label.name !== val),
                      message: i18n.t('标签已存在，请重新输入'),
                      trigger: 'blur',
                  },
              ],
          },
          labelDetail: {},
          colorDropdownShow: false,
          colorList: LABEL_COLOR_LIST,
          labelLoading: false,
          proxyPlaceholder: '',
          isAllowSetMultipleTrigger: false, // 允许设置多个触发器
        };
    },
    computed: {
        ...mapState({
            username: state => state.username,
            timeout: state => state.template.time_out,
            infoBasicConfig: state => state.infoBasicConfig,
        }),
        ...mapState('project', {
            projectId: state => state.project_id,
            projectName: state => state.projectName,
            authActions: state => state.authActions,
        }),
        ...mapState('template', {
            templateId: state => state.template_id,
            spaceId: state => state.spaceId,
        }),
    },
    async mounted() {
        // 模板没有设置执行代理人时，默认使用项目下的执行代理人
        // if (!this.formData.executorProxy.length) {
        //   this.setExecutorProxy()
        // }
        this.$refs.nameInput.focus();
        // 获取空间配置判断是否允许设置多个触发器
        const res = await this.getNotAuthSpaceConfig();
        if (res.data.allow_multiple_triggers) {
            const { name } = res.data.allow_multiple_triggers;
            const result = await this.checkSpaceConfig({
                id: this.spaceId,
                name,
            });
            if (result) {
                this.isAllowSetMultipleTrigger = result.data.value === 'true';
            }
        } else {
            this.isAllowSetMultipleTrigger = false;
        }
    },
    methods: {
        ...mapMutations('template/', [
          'setTplConfig',
        ]),
        ...mapActions('project', [
          'getProjectConfig',
          'createTemplateLabel',
        ]),
        ...mapActions('spaceConfig/', [
            'getNotAuthSpaceConfig',
            'checkSpaceConfig',
        ]),
        onEditLabel() {
            if (!this.hasPermission(['project_edit'], this.authActions)) {
                const resourceData = {
                    project: [
                        {
                            id: this.projectId,
                            name: this.projectName,
                        },
                    ],
                };
                this.applyForPermission(
                    ['project_edit'],
                    this.authActions,
                    resourceData
                );
                return;
            }
            this.labelDetail = { color: '#1c9574', name: '', description: '' };
            this.labelDialogShow = true;
            this.colorDropdownShow = false;
        },
        onManageLabel() {
            if (!this.hasPermission(['project_view'], this.authActions)) {
                const resourceData = {
                    project: [
                        {
                            id: this.projectId,
                            name: this.projectName,
                        },
                    ],
                };
                this.applyForPermission(
                    ['project_view'],
                    this.authActions,
                    resourceData
                );
                return;
            }
            const { href } = this.$router.resolve({
                name: 'projectConfig',
                params: { id: this.projectId },
                query: { configActive: 'label_config' },
            });
            window.open(href, '_blank');
        },
        getTemplateConfig() {
            const {
                name,
                category,
                description,
                executorProxy,
                notifyReceiver,
                receiverGroup,
                notifyType,
                template_labels,
                defaultFlowType,
                triggers,
                webhookConfigs,
            } = this.formData;
            // eslint-disable-next-line camelcase
            if (webhookConfigs?.extra_info) {
                webhookConfigs.extra_info.interval = typeof webhookConfigs.extra_info.interval !== 'number' ? parseInt(webhookConfigs.extra_info.interval, 10) : webhookConfigs.extra_info.interval;
                webhookConfigs.extra_info.retry_times = typeof webhookConfigs.extra_info.retry_times !== 'number' ? parseInt(webhookConfigs.extra_info.retry_times, 10) : webhookConfigs.extra_info.retry_times;
                webhookConfigs.extra_info.timeout = typeof webhookConfigs.extra_info.timeout !== 'number' ? parseInt(webhookConfigs.extra_info.timeout, 10) : webhookConfigs.extra_info.timeout;
                webhookConfigs.extra_info.headers = webhookConfigs.extra_info.headers.filter(item => item.key !== '');
            }
            return {
                name,
                category,
                description,
                template_labels,
                executor_proxy: executorProxy.length === 1 ? executorProxy[0] : '',
                more_receiver: notifyReceiver,
                receiver_group: receiverGroup,
                notify_type: { success: notifyType[0], fail: notifyType[1] },
                default_flow_type: defaultFlowType,
                triggers,
                webhook_configs: webhookConfigs,
                enable_webhook: this.enableWebhook,
            };
        },
        jumpProjectManagement() {
            if (this.isViewMode) return;
            if (this.authActions.includes('project_edit')) {
                const { href } = this.$router.resolve({
                    name: 'projectConfig',
                    params: { id: this.projectId },
                });
                window.open(href, '_blank');
            } else {
                const resourceData = {
                    project: [
                        {
                            id: this.projectId,
                            name: this.projectName,
                        },
                    ],
                };
                this.applyForPermission(
                    ['project_edit'],
                    this.authActions,
                    resourceData
                );
            }
        },
        onSelectNotifyConfig(formData) {
            const { notifyType, receiverGroup, receiver } = formData;
            this.formData.notifyType = notifyType;
            this.formData.notifyReceiver = receiver;
            this.formData.receiverGroup = receiverGroup;
        },
        onTriggerConfigChange(triggers) {
            this.formData.triggers = triggers;
        },
        onHttpCallbackChange(val, isEnableWebhook = false) {
            if (isEnableWebhook) {
                this.enableWebhook = val;
            } else {
                this.formData.webhookConfigs = val;
            }
        },
        onSaveConfig() {
            this.$refs.configForm.validate().then(async (result) => {
                if (!result) {
                    return;
                }
                const validation = this.$refs.httpCallbackForm ? await this.$refs.httpCallbackForm.validate() : true;
                if (!validation) {
                    return;
                }
                const data = this.getTemplateConfig();
                this.setTplConfig(data);
                this.closeTab();
                this.$emit('templateDataChanged', 'tabTemplateConfig');
            });
        },
        beforeClose() {
            if (this.isViewMode) {
                this.closeTab();
                return true;
            }
            const {
                name,
                category,
                description,
                template_labels,
                executor_proxy,
                notify_receivers,
                notify_type,
                default_flow_type,
                webhook_configs,
                enable_webhook,
            } = this.$store.state.template;
            const originData = {
                name,
                category,
                description,
                template_labels,
                executor_proxy,
                more_receiver: notify_receivers.receiver?.split(',') || [],
                receiver_group: notify_receivers.receiver_group,
                notify_type,
                default_flow_type,
                webhook_configs,
                enable_webhook,
            };
            const editingData = this.getTemplateConfig();
            if (tools.isDataEqual(originData, editingData)) {
                this.closeTab();
                return true;
            }
            this.$bkInfo({
                ...this.infoBasicConfig,
                confirmFn: () => {
                    this.closeTab();
                },
            });
            return false;
        },
        closeTab() {
            this.$emit('closeTab');
        },
        editLabelConfirm() {
            if (this.labelLoading) {
                return;
            }
            this.labelLoading = true;
            try {
                this.$refs.labelForm.validate().then(async (result) => {
                    if (result) {
                        const { color, name, description } = this.labelDetail;
                        const { project_id } = this.$route.params;
                        const data = {
                            creator: this.username,
                            project_id: Number(project_id),
                            color,
                            name,
                            description,
                        };
                        const resp = await this.createTemplateLabel(data);
                        if (resp.result) {
                            this.$emit('updateTemplateLabelList');
                            this.labelDialogShow = false;
                            this.formData.labels.push(resp.data.id);
                            this.$bkMessage({
                                message: i18n.t('标签新建成功'),
                                theme: 'success',
                            });
                        }
                    }
                });
            } catch (e) {
                console.log(e);
            } finally {
                this.labelLoading = false;
            }
        },
        // 获取代理人设置数据
        async setExecutorProxy() {
            try {
                const resp = await this.getProjectConfig(this.projectId);
                if (resp.result) {
                    const {
                        executor_proxy: execProxy,
                        executor_proxy_exempts: execProxyExempts,
                    } = resp.data;
                    if (execProxy) {
                        this.formData.executorProxy = [execProxy];
                    }
                    this.proxyPlaceholder = i18n.t(
                        '项目执行代理人(n)；免代理用户(m)',
                        {
                            n: execProxy || '--',
                            m: execProxyExempts || '--',
                        }
                    );
                }
            } catch (e) {
                console.log(e);
            }
        },
        onSelectLabel(labels) {
            this.formData.template_labels = labels;
        },
        handleDeleteLabel(id) {
            this.formData.template_labels = this.formData.template_labels.filter(item => item.id !== id);
        },
    },
};
</script>

<style lang="scss" scoped>
@import "../../../../scss/config.scss";
@import "../../../../scss/mixins/scrollbar.scss";
.config-wrapper {
    height: calc(100vh - 60px);
    background: none;
    border: none;
    .form-area {
        padding: 30px 30px 0;
        height: calc(100% - 49px);
        overflow-y: auto;
        @include scrollbar;
    }
    .form-section {
        margin-bottom: 30px;
        & > h4 {
            margin: 0 0 24px 0;
            padding-bottom: 10px;
            color: #313238;
            font-weight: bold;
            font-size: 14px;
            border-bottom: 1px solid #cacedb;
        }
        .tip-desc {
            font-size: 12px;
            font-weight: normal;
            margin-left: 20px;
            color: #979ba5;
        }
    }
    .btn-wrap {
        padding: 8px 30px;
        border-top: 1px solid #cacedb;
        .bk-button {
            margin-right: 10px;
            padding: 0 25px;
        }
    }
    ::v-deep .bk-label {
        font-size: 12px;
    }
    .user-selector {
        display: block;
    }
    .category-tips {
        position: absolute;
        right: -20px;
        top: 10px;
        font-size: 16px;
        color: #c4c6cc;
        cursor: pointer;
        &:hover {
            color: #f4aa1a;
        }
    }
}
.executor-proxy-desc {
    font-size: 12px;
    line-height: 16px;
    margin-top: 5px;
    color: #b8b8b8;
    .project-management {
        color: #3a84ff;
        cursor: pointer;
    }
    .disabled {
        color: #dcdee5;
        cursor: not-allowed;
    }
    .bloack {
        display: block;
    }
}
.bk-tooltip-ref {
    width: 100%;
}
.cascade-trigger {
    display: flex;
    align-items: center;
    padding: 0 0 0 8px;
    background: #ffffff;
    border: 1px solid #c4c6cc;
    border-radius: 2px;
    width: 100%;
    &.focus {
        border-color: #3a84ff;
    }
    .label-list {
        flex: 1;
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 6px;
        min-height: 32px;
        padding: 7px 0 9px 0;
        .label-item {
            height: 16px;
            font-size: 12px;
            display: flex;
            align-items: center;
            padding: 0 8px;
            border-radius: 11px;
            color: #ffffff;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            .delete-icon {
                font-size: 16px !important;
                margin-left: 5px;
                cursor: pointer;
            }
        }
    }
    .angle-icon {
        width: 30px;
        height: 100%;
        font-size: 16px !important;
        color: #979ba5;
        &.is-show {
            transform: rotate(180deg);
        }
    }
}
</style>
