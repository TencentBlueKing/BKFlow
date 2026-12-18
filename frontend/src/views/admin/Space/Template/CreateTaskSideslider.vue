<template>
  <bk-sideslider
    :is-show="isShow"
    :width="640"
    :title="$t('新建任务')"
    class="create-task-slider"
    :quick-close="!createLoading"
    :before-close="handleBeforeClose">
    <template slot="content">
      <bk-form
        ref="createTaskForm"
        :label-width="100"
        :model="taskFormData">
        <bk-form-item
          :label="$t('任务名称')"
          :required="true"
          property="name"
          :rules="rules.name">
          <bk-input
            v-model="taskFormData.name"
            :maxlength="stringLength.TASK_NAME_MAX_LENGTH"
            :show-word-limit="true" />
        </bk-form-item>
        <!-- <bk-form-item
          :label="$t('任务凭证')"
          property="constants">
          <RenderForm
            ref="renderForm"
            v-model="renderCredentialData"
            :scheme="renderCredentialConfig"
            :constants="credentialVariables"
            :form-option="renderCredentialOption" />
          <NoData
            v-if="isNoCredentialData"
            :message="$t('暂无凭证')" />
        </bk-form-item> -->
        <bk-form-item
          ref="codeFormItem"
          :label="$t('请求参数')"
          :desc="$t('流程的入参')"
          property="constants">
          <div class="bk-button-group">
            <bk-button
              :class="
                taskFormData.mode === 'form'
                  ? 'is-selected'
                  : ''
              "
              @click="taskFormData.mode = 'form'">
              {{ $t("表单模式") }}
            </bk-button>
            <bk-button
              :class="
                taskFormData.mode === 'json'
                  ? 'is-selected'
                  : ''
              "
              @click="taskFormData.mode = 'json'">
              {{ $t("json模式") }}
            </bk-button>
          </div>
          <div
            v-if="taskFormData.mode === 'form'"
            class="form-wrapper">
            <TaskParamEdit
              ref="taskParamEdit"
              :template-id="row.id"
              :editable="true"
              :constants="pipelineTree.constants" />
            <bk-collapse
              v-if="isUnreferencedShow"
              accordion>
              <bk-collapse-item name="1">
                {{ $t("查看未引用变量") }}
                <div slot="content">
                  <TaskParamEdit
                    :template-id="row.id"
                    :editable="false"
                    :constants="unReferencedConstants" />
                </div>
              </bk-collapse-item>
            </bk-collapse>
          </div>
          <div
            v-else
            class="code-wrapper">
            <FullCodeEditor
              ref="fullCodeEditor"
              v-model="taskFormData.constants"
              :options="{
                language: 'json',
                placeholder: { '${key}': 'value' },
              }" />
            <p
              v-if="!isJsonConstantsValid"
              v-bk-tooltips.top="
                $t('请求参数格式不正确，应为JSON格式')
              "
              class="valid-error-tips bk-icon icon-exclamation-circle-shape" />
          </div>
        </bk-form-item>
        <bk-form-item
          :label="$t('标签')"
          :property="'labels'">
          <label-cascade
            :value="taskFormData.labels"
            scope="task"
            @confirm="handleSelected">
            <template #trigger="{ list, isShow }">
              <div
                :class="['cascade-trigger', { focus: isShow }]">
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
                      @click="handleDeleteLabel(label.id)" />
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
      </bk-form>
    </template>
    <template slot="footer">
      <bk-button
        class="mr10"
        theme="primary"
        @click="createTaskConfirm">
        {{ $t("提交") }}
      </bk-button>
      <bk-button
        theme="default"
        @click="handleCancel">
        {{ $t("取消") }}
      </bk-button>
    </template>
  </bk-sideslider>
</template>
<script>
import { STRING_LENGTH } from '@/constants/index.js';
import { mapState, mapActions, mapMutations } from 'vuex';
import moment from 'moment-timezone';
import FullCodeEditor from '@/components/common/FullCodeEditor.vue';
import TaskParamEdit from '../../../template/TemplateMock/MockExecute/components/TaskParamEdit.vue';
import tools from '@/utils/tools.js';
import LabelCascade from '../common/LabelCascade.vue';

export default {
    name: 'CreateTaskSideslider',
    components: {
        FullCodeEditor,
        TaskParamEdit,
        LabelCascade,
    },
    props: {
        isShow: {
            type: Boolean,
            default: false,
        },
        row: {
            type: Object,
            default: () => ({}),
        },
    },
    data() {
        return {
            taskFormData: {},
            pipelineTree: {},
            // 打开侧滑初始化后的基线，用于判断是否有未保存修改
            baseline: null,
            rules: {
                name: [
                    {
                        required: true,
                        message: this.$t('必填项'),
                        trigger: 'blur',
                    },
                ],
            },
            stringLength: STRING_LENGTH,
            createLoading: false,
            unReferencedConstants: {},
        };
    },
    computed: {
        ...mapState({
            spaceId: state => state.spaceId,
            username: state => state.username,
        }),
        isJsonConstantsValid() {
            const { constants, mode } = this.taskFormData;
            return mode === 'json' ? tools.checkIsJSON(constants) : true;
        },
        isUnreferencedShow() {
            const variableKeys = Object.keys(this.unReferencedConstants);
            const unreferenced = variableKeys.filter(key => this.unReferencedConstants[key].show_type === 'show');
            return !!unreferenced.length;
        },
        isDirty() {
            if (!this.baseline) return false;
            return JSON.stringify(this.toComparable())
                !== JSON.stringify(this.baseline);
        },
    },
    watch: {
        isShow: {
            handler(val) {
                if (val) {
                    this.loadInitialData();
                } else {
                    this.taskFormData = {};
                    this.pipelineTree = {};
                    this.unReferencedConstants = {};
                    this.baseline = null;
                }
            },
            immediate: true,
        },
    },
    methods: {
        ...mapActions('template/', ['getPreviewTaskTree']),
        ...mapActions('task/', ['createTask']),
        ...mapMutations('template/', ['setPipelineTree']),
        async loadInitialData() {
            this.baseline = null;
            try {
                this.taskFormData = {
                    mode: 'form',
                    template_id: this.row.id,
                    name: `${this.row.name}_${moment().format('YYYYMMDDHHmmss')}`,
                    creator: this.username,
                    constants: '',
                    labels: [],
                };
                const resp = await this.getPreviewTaskTree({
                    templateId: this.row.id,
                    is_all_nodes: true,
                });
                const {
                    pipeline_tree: pipelineTree,
                    constants_not_referred: notReferredConstants,
                } = resp.data;
                this.setPipelineTree(pipelineTree);
                this.pipelineTree = pipelineTree;
                this.unReferencedConstants = notReferredConstants;
            } catch (error) {
                console.warn(error);
            } finally {
                this.baseline = this.toComparable();
            }
        },
        // 表单可比快照
        toComparable() {
            return {
                name: this.taskFormData.name || '',
                mode: this.taskFormData.mode || 'form',
                constants: this.taskFormData.constants || '',
                labels: (this.taskFormData.labels || []).map(item => item.id).sort(),
                paramValues: this.extractParamValues(this.pipelineTree.constants),
            };
        },
        extractParamValues(constants = {}) {
            return Object.keys(constants).reduce((acc, key) => {
                acc[key] = constants[key] && constants[key].value;
                return acc;
            }, {});
        },
        handleBeforeClose() {
            if (this.createLoading) return false;
            if (!this.isDirty) {
                this.closeSlider();
                return true;
            }
            this.confirmLeave(() => this.closeSlider());
            return false;
        },
        confirmLeave(onConfirm) {
            let resolved = false;
            const resolve = (leave) => {
                if (resolved) return;
                resolved = true;
                if (leave && typeof onConfirm === 'function') onConfirm();
            };
            this.$bkInfo({
                title: this.$t('确定离开当前页面？'),
                subTitle: this.$t('离开后未保存的修改将丢失'),
                maskClose: false,
                width: 450,
                confirmFn: () => resolve(true),
                cancelFn: () => resolve(false),
                closeFn: () => resolve(false),
            });
        },
        closeSlider() {
            this.$emit('close');
        },
        async createTaskConfirm() {
            try {
                const isFormValid = await this.$refs.createTaskForm.validate();
                const isParamsValid = this.taskFormData.mode === 'json'
                        ? this.isJsonConstantsValid
                        : await this.$refs.taskParamEdit.validate();

                if (!isFormValid || !isParamsValid) {
                    this.createLoading = false;
                    return;
                }

                this.createLoading = true;
                const constants = await this.getParameterConstants();
                const resp = await this.createTask({
                    spaceId: this.spaceId,
                    params: {
                        ...this.taskFormData,
                        label_ids: this.taskFormData.labels.map(label => label.id),
                        constants,
                    },
                });

                if (resp.result) {
                    this.$bkMessage({
                        message: this.$t('任务创建成功'),
                        theme: 'success',
                    });
                    const { href } = this.$router.resolve({
                        name: 'taskExecute',
                        params: {
                            spaceId: this.spaceId,
                        },
                        query: {
                            instanceId: resp.data.id,
                        },
                    });
                    window.open(href, '_blank');
                    this.$emit('close');
                }
            } catch (error) {
                console.warn(error);
            } finally {
                this.createLoading = false;
            }
        },
        async getParameterConstants() {
            const { constants, mode } = this.taskFormData;
            if (mode === 'json') {
                return JSON.parse(constants);
            }
            const variableData = await this.$refs.taskParamEdit.getVariableData();
            return Object.values(variableData).reduce(
                (acc, cur) => Object.assign(acc, { [cur.key]: cur.value }),
                {}
            );
        },
        handleCancel() {
            this.handleBeforeClose();
        },
        handleSelected(val) {
            this.taskFormData.labels = val;
        },
        handleDeleteLabel(val) {
            this.taskFormData.labels = this.taskFormData.labels.filter(item => item.id !== val);
        },
    },
};
</script>
<style lang="scss">
@import "../../../../scss/mixins/scrollbar.scss";
.create-task-slider {
    .bk-sideslider-wrapper {
        display: flex;
        flex-direction: column;
    }
    .bk-sideslider-content {
        height: max-content;
        padding: 28px 24px 8px;
        @include scrollbar;
    }
    .bk-sideslider-footer {
        height: max-content;
        padding: 24px 0 24px 124px;
        background: none !important;
    }
    .bk-button-group {
        margin-bottom: 8px;
    }
    .bk-form-item {
        .form-wrapper {
            padding: 12px;
            background: #f0f1f5;
            border-radius: 2px;
        }
        .code-wrapper {
            height: 300px;
        }
        .valid-error-tips {
            position: absolute;
            top: 12px;
            right: 0;
            color: #ea3636;
            cursor: pointer;
            font-size: 16px;
        }
        &:not(:first-child) {
            margin-top: 28px;
        }
    }
    .render-form {
        .rf-group-name .name {
            font-weight: normal;
        }
    }
    .bk-collapse-item-header {
        margin-top: 20px;
        font-weight: 600;
        color: #313238;
        background: #e4e6ed;
        &:hover {
            color: #313238;
            background: #e4e6ed;
        }
    }
}
.cascade-trigger {
    display: flex;
    align-items: center;
    width: 411px;
    padding: 0 0 0 8px;
    background: #ffffff;
    border: 1px solid #c4c6cc;
    border-radius: 2px;
    &.focus {
        border-color: #3a84ff;
    }
    .label-list {
        flex: 1;
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 6px;
        height: 100%;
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
