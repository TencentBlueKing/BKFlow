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
<template>
  <div
    v-bkloading="{ isLoading: templateDataLoading || singleAtomListLoading , zIndex: 100 }"
    :class="['template-page', { 'tpl-view-model': isViewMode }]">
    <div
      v-if="!templateDataLoading"
      class="pipeline-canvas-wrapper">
      <TemplateHeader
        ref="templateHeader"
        :name="name"
        :project-id="projectId"
        :type="type"
        :common="common"
        :template-id="templateId"
        :is-global-variable-update="isGlobalVariableUpdate"
        :is-template-data-changed="isTemplateDataChanged"
        :template-saving="templateSaving"
        :create-task-saving="createTaskSaving"
        :template-mocking="templateMocking"
        :active-tab="activeSettingTab"
        :tpl-actions="tplActions"
        :is-edit-process-page="isEditProcessPage"
        :is-preview-mode="isPreviewMode"
        :exclude-node="excludeNode"
        :execute-scheme-saving="executeSchemeSaving"
        :lasted-pipeline-tree="lastedPipelineTree"
        :comp-version="compVersion"
        :tpl-snapshot-id="tplSnapshotId"
        :latested-version="latestedVersion"
        :is-enable-version-manage="isEnableVersionManage"
        :tpl-info-and-var-change="tplInfoAndVarChange"
        @jumpToTemplateMock="jumpToTemplateMock"
        @goBackViewMode="goBackViewMode"
        @goBackToTplEdit="goBackToTplEdit"
        @onClosePreview="onClosePreview"
        @onOpenExecuteScheme="onOpenExecuteScheme"
        @onChangePanel="onChangeSettingPanel"
        @onSaveTemplate="onSaveTemplate"
        @viewAllVerison="onViewAllVerison"
        @selectVersionChange="onSelectVersionChange"
        @rollbackVersion="onRollbackVersion"
        @publishTemplate="onPublishTemplate"
        @editTemplate="onEditTemplate" />
      <template v-if="isEditProcessPage">
        <FlowEditBridge
          v-if="useCanvasEditor && !isViewMode"
          ref="flowEditRef"
          :flow-id="String(templateId)"
          :api-config="tplCanvasEditorApiConfig"
          :permissions="{ canSave: true }"
          :enable-debug="true"
          :enable-version="isEnableVersionManage"
          :flow-version="compVersion"
          :on-before-leave="handleBeforeLeave"
          @save="onSaveFlowTemplate"
          @subflow-view="onViewSubflow"
          @back="handleFlowBack"
          @exit-edit="handleFlowBack"
          @label-manage="handleLabelManage" />
        <FlowViewBridge
          v-if="useCanvasEditor && isViewMode"
          ref="flowViewRef"
          :flow-id="String(templateId)"
          :api-config="tplCanvasEditorApiConfig"
          :thumbnail="false"
          :enable-version="isEnableVersionManage"
          :flow-version="compVersion"
          :on-execute-success="onFlowExecuteSuccess"
          @label-manage="handleLabelManage"
          @edit="onEditFlowTemplate"
          @back="handleFlowBack" />
        <!-- 子流程更新提示 -->
        <SubflowUpdateTips
          v-if="subflowShouldUpdated.length > 0"
          class="update-tips"
          :list="subflowShouldUpdated"
          :locations="locations"
          :is-view-mode="isViewMode"
          @viewClick="viewUpdatedNode"
          @foldClick="clearDotAnimation" />
        <component
          :is="templateComponentName"
          ref="processCanvas"
          :key="`${isViewMode}-${isChangeTplVersionTime}-${isNeedToProhibitEdit}`"
          class="canvas-comp-wrapper"
          :editable="isViewMode ? false : !isNeedToProhibitEdit"
          :show-palette="isViewMode ? false : !isNeedToProhibitEdit"
          :canvas-data="canvasData"
          :node-variable-info="nodeVariableInfo"
          :template-id="templateId"
          :space-id="spaceId"
          :space-related-config="spaceRelatedConfig"
          @onLineChange="onLineChange"
          @onLocationChange="onLocationChange"
          @onLocationMoveDone="onLocationMoveDone"
          @onFormatPosition="onFormatPosition"
          @onTogglePerspective="onTogglePerspective"
          @templateDataChanged="templateDataChanged"
          @onConditionClick="onOpenConditionEdit"
          @onShowNodeConfig="onShowNodeConfig"
          @updateCondition="setBranchCondition($event)"
          @onShowLoopVariables="onShowLoopVariables"
          @onLoopGroupResizeEnd="onLoopGroupResizeEnd" />
      </template>
      <div class="side-content">
        <node-config
          v-if="isNodeConfigPanelShow"
          ref="nodeConfig"
          :is-view-mode="isViewMode || isNeedToProhibitEdit"
          :is-show="isNodeConfigPanelShow"
          :atom-list="atomList"
          :atom-type-list="atomTypeList"
          :template-labels="templateLabels"
          :common="common"
          :node-id="idOfNodeInConfigPanel"
          :back-to-variable-panel="backToVariablePanel"
          :is-not-exist-atom-or-version="isNotExistAtomOrVersion"
          :space-related-config="spaceRelatedConfig"
          :is-enable-version-manage="isEnableVersionManage"
          :is-plugin-scope-hidden="isPluginScopeHidden"
          @globalVariableUpdate="globalVariableUpdate"
          @updateNodeInfo="onUpdateNodeInfo"
          @templateDataChanged="templateDataChanged"
          @close="closeConfigPanel"
          @viewAllSubflowVerison="viewAllSubflowVerison"
          @closeSubflowVersionPanel="closeSubflowVersionPanel" />
        <loop-global-variables
          v-if="isLoopVariablePanelShow"
          :loop-node-id="loopNodeIdForVariables"
          :is-view-mode="isViewMode"
          @close="isLoopVariablePanelShow = false"
          @updateVariable="onUpdateLoopVariable"
          @addVariable="onAddLoopVariable"
          @deleteVariable="onDeleteLoopVariable"
          @onChangeVariableOutput="onChangeLoopVariableOutput"
          @onLoopVariableCitedNodeClick="onLoopVariableCitedNodeClick" />
        <condition-edit
          v-if="isShowConditionEdit"
          ref="conditionEdit"
          :is-show="isShowConditionEdit"
          :is-readonly="isViewMode || isNeedToProhibitEdit"
          :gateways="conditionEditGateways"
          :condition-data="conditionData"
          :loop-node-id="conditionEditLoopNodeId"
          :back-to-variable-panel="backToVariablePanel"
          :space-related-config="spaceRelatedConfig"
          @onBeforeClose="onBeforeClose"
          @updateCanvasCondition="updateCanvasCondition"
          @close="onCloseConfigPanel" />
        <template-setting
          :is-view-mode="isViewMode || isNeedToProhibitEdit"
          :project-info-loading="projectInfoLoading"
          :template-label-loading="templateLabelLoading"
          :template-labels="templateLabels"
          :template-id="templateId"
          :active-tab.sync="activeSettingTab"
          :snapshoots="snapshoots"
          :common="common"
          @viewClick="viewUpdatedNode"
          @templateDataChanged="templateDataChanged"
          @onCitedNodeClick="onCitedNodeClick"
          @modifyTemplateData="modifyTemplateData"
          @createSnapshoot="onCreateSnapshoot"
          @useSnapshoot="onUseSnapshoot"
          @updateSnapshoot="onUpdateSnapshoot" />
        <!-- :is-show="isShowVersionList" -->
        <version-list
          v-if="isShowVersionList"
          ref="versionList"
          :is-view-mode="isViewMode"
          :sub-template-id="subTemplateId"
          :tpl-snapshot-id="tplSnapshotId"
          :space-id="spaceId"
          :is-subflow-node-config="isSubflowNodeConfig"
          @refreshVersionList="onRefreshVersionList"
          @close="onCloseVersionListPanel"
          @rollbackVersion="onRollbackVersion"
          @editVersionListItem="onEditVersionListItem" />
      </div>
      <bk-dialog
        width="400"
        ext-cls="common-dialog"
        :theme="'primary'"
        :mask-close="false"
        :show-footer="false"
        :value="multipleTabDialogShow"
        data-test-id="templateEdit_form_commonDialog"
        @cancel="multipleTabDialogShow = false">
        <div class="multiple-tab-dialog-content">
          <h3>{{ $t('确定保存修改的内容？') }}</h3>
          <p><i class="bk-icon icon-exclamation-circle">{{ $t('当前流程模板在浏览器多个标签页打开') }}</i></p>
          <div class="action-wrapper">
            <bk-button
              theme="primary"
              @click="onMultipleTabConfirm">
              {{ $t('确定') }}
            </bk-button>
            <bk-button
              theme="default"
              @click="multipleTabDialogShow = false">
              {{ $t('取消') }}
            </bk-button>
          </div>
        </div>
      </bk-dialog>
      <bk-dialog
        ext-cls="template-edit-dialog"
        :theme="'primary'"
        :mask-close="false"
        :show-footer="false"
        :value="isExecuteSchemeDialog"
        data-test-id="templateEdit_form_tempEditDialog"
        @cancel="isExecuteSchemeDialog = false">
        <div class="template-edit-dialog-content">
          <div class="save-tpl-tips">
            {{ tplEditDialogTip }}
          </div>
          <p
            v-if="isMultipleTabCount > 1"
            class="multiple-tab-dialog-tip">
            <i class="bk-icon icon-exclamation-circle">{{ $t('当前流程模板在浏览器多个标签页打开') }}</i>
          </p>
          <div class="action-wrapper">
            <bk-button
              theme="primary"
              :loading="templateSaving || executeSchemeSaving"
              @click="onConfirmSave">
              {{ $t('确定') }}
            </bk-button>
            <bk-button
              theme="default"
              :disabled="templateSaving || executeSchemeSaving"
              @click="onCancelSave">
              {{ $t('取消') }}
            </bk-button>
          </div>
        </div>
      </bk-dialog>
    </div>
  </div>
</template>
<script>
  import nodeDoubleClickGuideUrl from '@/assets/images/node-double-click-guide.gif';
  import i18n from '@/config/i18n/index.js';
  import { mapState, mapGetters, mapActions, mapMutations } from 'vuex';
  // moment用于时区使用
  import moment from 'moment-timezone';
  import { uuid } from '@/utils/uuid.js';
  import tools from '@/utils/tools.js';
  import atomFilter from '@/utils/atomFilter.js';
  import validatePipeline from '@/utils/validatePipeline.js';
  import TemplateHeader from './TemplateHeader.vue';
  import TemplateSetting from './TemplateSetting/index.vue';
  import NodeConfig from './NodeConfig/NodeConfig.vue';
  import ConditionEdit from './ConditionEdit.vue';
  import tplSnapshoot from '@/utils/tplSnapshoot.js';
  import tplTabCount from '@/utils/tplTabCount.js';
  import Guide from '@/utils/guide.js';
  import permission from '@/mixins/permission.js';
  import { STRING_LENGTH } from '@/constants/index.js';
  import { NODES_SIZE_POSITION } from '@/constants/nodes.js';
  import DealVarDirtyData from '@/utils/dealVarDirtyData.js';
  import { graphToJson, generateGraphData } from '@/utils/graphJson.js';
  import VerticalCanvas from '@/components/canvas/VerticalCanvas/index.vue';
  import ProcessCanvas from '@/components/canvas/ProcessCanvas/index.vue';
  import StageCanvas from '@/components/canvas/StageCanvas/MainStageCanvas.vue';
  import VersionList from './VersionList.vue';
  import bus from '@/utils/bus.js';
  import SubflowUpdateTips from './SubflowUpdateTips.vue';
  import LoopGlobalVariables from './NodeConfig/LoopGlobalVariables.vue';
  import { cloneDeepWith } from 'lodash';

  export default {
    name: 'TemplateEdit',
    components: {
      TemplateHeader,
      // TaskSelectNode,
      NodeConfig,
      ConditionEdit,
      TemplateSetting,
      SubflowUpdateTips,
      // BatchUpdateDialog,
      VerticalCanvas,
      ProcessCanvas,
      StageCanvas,
      VersionList,
      LoopGlobalVariables,
    },
    mixins: [permission],
    props: {
      templateId: {
        type: [Number, String],
        default: '',
      },
      type: {
        type: String,
        default: '',
      },
      common: {
        type: String,
        default: '',
      },
      entrance: {
        type: String,
        default: '',
      },
    },
    data() {
      return {
        isSchemaListChange: false,
        executeSchemeSaving: false,
        taskSchemeList: [],
        isPreviewMode: false,
        isExecuteSchemeDialog: false,
        isBackViewMode: false,
        isExecuteScheme: false, // 是否为执行方案
        isEditProcessPage: true,
        excludeNode: [],
        singleAtomListLoading: false,
        projectInfoLoading: false,
        templateDataLoading: false,
        templateSaving: false,
        createTaskSaving: false,
        saveAndCreate: false,
        pid: undefined, // 公共流程创建任务需要跳转到所选业务
        isGlobalVariableUpdate: false, // 全局变量是否有更新
        isTemplateDataChanged: false,
        isShowConditionEdit: false,
        isNodeConfigPanelShow: false, // 右侧模板是否展开
        isSelectorPanelShow: false, // 右侧子流程模板是否展开
        isLeaveDialogShow: false,
        isShowVersionList: false, // 是否展开右侧版本列表
        activeSettingTab: '',
        allowLeave: false,
        leaveToPath: '',
        idOfNodeInConfigPanel: '',
        atomList: [],
        atomTypeList: {
          tasknode: [],
          subflow: [],
        },
        constructedSubprocessInfo: null, // 非最新已发布版本时，从对应版本的 pipeline_tree 构造的 subprocess_info
        thirdPartyList: {},
        apiExistMap: {}, // api插件是否存在
        snapshoots: [],
        snapshootTimer: null,
        templateLabels: [],
        templateLabelLoading: false,
        tplUUID: uuid(),
        tplActions: [],
        conditionData: {},
        multipleTabDialogShow: false,
        tplEditingTabCount: 0, // 正在编辑的模板在同一浏览器打开的数目
        isBatchUpdateDialogShow: false,
        backToVariablePanel: false,
        nodeGuideConfig: {
          el: '',
          width: 150,
          placement: 'bottom',
          once: true,
          arrow: true,
          img: {
            height: 112,
            url: nodeDoubleClickGuideUrl,
          },
          text: [
            {
              type: 'name',
              val: i18n.t('双击左键'),
            },
            {
              type: 'text',
              val: i18n.t('可以快捷打开节点配置面板'),
            },
          ],
        },
        typeOfNodeNameEmpty: '', // 新建流程未选择插件的节点类型
        totalPage: 0,
        currentPage: 0,
        limit: 25,
        offset: 0,
        pollingTimer: null,
        isPageOver: false,
        isThrottled: false, // 滚动节流 是否进入cd
        validateConnectFailList: [], // 节点校验失败列表
        isPerspective: false, // 流程是否透视
        nodeVariableInfo: {}, // 节点输入输出变量
        initType: '', // 记录最初的流程类型
        isMultipleTabCount: 0,
        isNotExistAtomOrVersion: false, // 选中的节点插件/插件版本是否存在
        isParallelGwErrorMsg: '', // 缺少汇聚网关的报错信息
        compVersion: '', // 模板版本
        tplSpaceId: '', // 模板对应的空间id
        spaceRelatedConfig: {}, // 空间相关配置
        templateMocking: false,
        isSubflowNeedToUpdate: false,
        isSubflowNodeConfig: false,
        lastedPipelineTree: {},
        subTemplateId: '',
        tplSnapshotId: '', // 最新版本id
        isChangeTplVersionTime: '',
        latestedVersion: '', // 最新版本
        isNeedToProhibitEdit: false,
        isEnableVersionManage: false,
        isPluginScopeHidden: false, // 空间插件配置白名单模式时隐藏第三方/API插件
        tplInfoAndVarChange: false, // 全局变量和基础信息发生变化
        isAtPublish: false,
        draftInfo: {},
        isManualVersionChange: true,
        // 循环流全局变量面板
        isLoopVariablePanelShow: false,
        loopNodeIdForVariables: '', // 当前打开全局变量面板的循环流节点ID
        conditionEditGateways: {}, // 条件编辑面板使用的gateways（支持循环流内部）
        conditionEditLoopNodeId: '',  // 条件编辑面板所属循环流节点ID（若在循环流内部）
      };
    },
    computed: {
      ...mapGetters('template/', ['isDeletedSubprocess']),
      ...mapState({
        atomConfig: state => state.atomForm.config,
        name: state => state.template.name,
        activities: state => state.template.activities,
        locations: state => state.template.location,
        lines: state => state.template.line,
        constants: state => state.template.constants,
        gateways: state => state.template.gateways,
        start_event: state => state.template.start_event,
        end_event: state => state.template.end_event,
        internalVariable: state => state.template.internalVariable,
        category: state => state.template.category,
        subprocess_info: state => state.template.subprocess_info,
        username: state => state.username,
        site_url: state => state.site_url,
        infoBasicConfig: state => state.infoBasicConfig,
        spaceId: state => state.template.spaceId,
        scopeInfo: state => state.template.scopeInfo,
        canvasMode: state => state.template.canvas_mode,
        isAdmin: state => state.isAdmin,
        isCurSpaceSuperuser: state => state.isCurSpaceSuperuser,
      }),
      ...mapState('project', {
        timeZone: state => state.timezone,
        projectId: state => state.project_id,
      }),
      hasDeletedSubprocess() {
        return Object.values(this.activities).some(node => node.type === 'SubProcess' && this.isDeletedSubprocess(node.template_id));
      },
      canvasData() {
        if (!this.locations.length) {
          const pipelineTree = this.getPipelineTree();
          return generateGraphData(pipelineTree);
        }
        const locations = this.locations.map((location) => {
          // 节点校验失败列表
          this.validateConnectFailList = [...new Set(this.validateConnectFailList)];
          const status = this.validateConnectFailList.includes(location.id) ? 'FAILED' : '';
          const data = { ...location, mode: 'edit', status };
          // 未开启版本管理直接取 store；开启后仅最新已发布版本用 store，其余从 pipeline_tree 构造
          const subprocessInfo = (!this.isEnableVersionManage || this.compVersion === this.latestedVersion)
            ? this.subprocess_info
            : this.constructedSubprocessInfo;
          if (
            subprocessInfo
            && location.type === 'subflow'
          ) {
            subprocessInfo.some((subflow) => {
              if (subflow.subprocess_node_id === location.id) {
                data.hasUpdated = subflow.expired;
                return true;
              }
              return false;
            });
          }
          return data;
        });
        return graphToJson({
          gateways: this.gateways,
          locations,
          lines: this.lines,
          canvasMode: this.canvasMode,
        });
      },
      subflowShouldUpdated() {
        // 未开启版本管理直接取 store；开启后仅最新已发布版本用 store，其余从 pipeline_tree 构造
        const subprocessInfo = (!this.isEnableVersionManage || this.compVersion === this.latestedVersion)
          ? this.subprocess_info
          : this.constructedSubprocessInfo;
        if (subprocessInfo) {
          const subflowShouldUpdateList = subprocessInfo.reduce((acc, cur) => {
            const nodeId = cur.subprocess_node_id;
            if (!this.activities[nodeId]) {
              return acc;
            }
            // const { scheme_id_list: schemeIdList = [] } = this.activities[nodeId];
            acc.push({
              ...cur,
              // scheme_id_list: schemeIdList,
            });
            return acc;
          }, []);
          return subflowShouldUpdateList;
        }
        return [];
      },
      tplEditDialogTip() {
        let tip = this.$t('确定保存流程并去设置执行方案？');
        if (this.type === 'clone') {
          tip = this.$t('确定保存克隆流程并去设置执行方案？');
        } else if (this.isBackViewMode || !this.isEditProcessPage) {
          tip = this.$t('确定保存修改的内容？');
        }
        return tip;
      },
      isViewMode() {
        return this.type === 'view' || !this.tplActions.some(action => ['EDIT', 'MOCK'].includes(action));
      },
      templateComponentName() {
          const canvasModeToComponentMap = {
            horizontal: 'ProcessCanvas',
            vertical: 'VerticalCanvas',
            stage: 'StageCanvas',
          };
          return canvasModeToComponentMap[this.canvasMode] || canvasModeToComponentMap.horizontal;
      },
    },
    watch: {
      isNodeConfigPanelShow(val) {
        if (!val) {
          this.atomTypeList.subflow.length = 0;
        }
      },
      constants() {
        if (this.isPerspective) {
          // 获取节点与变量的依赖关系
          this.getNodeVariableCitedData();
        }
      },
      '$route.params.type'(val) {
        const data = this.getTplTabData();
        if (val === 'edit') {
          tplTabCount.setTab(data, 'add');
          this.snapshoots = this.getTplSnapshoots();
        } else {
          tplTabCount.setTab(data, 'del');
        }
      },
    },
    created() {
      this.initType = this.type;
      this.initData();
    },
    async mounted() {
      this.openSnapshootTimer();
      window.addEventListener('beforeunload', this.handleBeforeUnload, false);
      window.addEventListener('unload', this.handleUnload.bind(this), false);
      this.getSpaceRelatedConfig();
      if (this.type === 'edit') {
        const data = this.getTplTabData();
        tplTabCount.setTab(data, 'add');
      }
    },
    beforeDestroy() {
      if (this.type === 'edit') {
        const data = this.getTplTabData();
        tplTabCount.setTab(data, 'del');
      }
      window.removeEventListener('beforeunload', this.handleBeforeUnload, false);
      window.removeEventListener('unload', this.handleUnload, false);
      this.resetTemplateData();
      this.hideGuideTips();
    },
    methods: {
      ...mapActions([
        'updateToken',
      ]),
      ...mapActions('template/', [
        'loadProjectBaseInfo',
        'loadTemplateData',
        'batchGetTemplateVersion',
        'saveTemplateData',
        'getLayoutedPipeline',
        'loadInternalVariable',
        'getVariableCite',
        'loadUniformApiMeta',
        'loadSpaceRelatedConfig',
        'getDraftVersionData',
        'gerTemplatePreviewData',
        'getTemplateVersionSnapshotList',
      ]),
      ...mapActions('task', [
        'loadSubflowConfig',
      ]),
      ...mapActions('atomForm/', [
        'loadSingleAtomList',
        'loadAtomConfig',
        'loadPluginServiceMeta',
      ]),
      ...mapActions('project/', [
        'getProjectLabelsWithDefault',
      ]),
      ...mapActions('spaceConfig/', [
        'getNotAuthSpaceConfig',
        'checkSpaceConfig',
        'getSpacePluginConfig',
      ]),
      ...mapMutations('template/', [
        'initTemplateData',
        'resetTemplateData',
        'setProjectBaseInfo',
        'setTemplateName',
        'setTemplateData',
        'addDeletedSubprocessIds',
        'setInnerLocation',
        'setLocation',
        'setLocationXY',
        'setLine',
        'setActivities',
        'setGateways',
        'setStartpoint',
        'setEndpoint',
        'setBranchCondition',
        'replaceTemplate',
        'replaceLineAndLocation',
        'setPipelineTree',
        'setInternalVariable',
        'setConstants',
        'editLoopInnerVariable',
        'addLoopInnerVariable',
        'deleteLoopInnerVariable',
        'setLoopInnerVariableOutput',
        'setLoopInnerConstants',
      ]),
      ...mapMutations('atomForm/', [
        'clearAtomForm',
      ]),
      ...mapMutations([
        'setSpaceId',
      ]),
      ...mapGetters('template/', [
        'getLocalTemplateData',
        'getPipelineTree',
      ]),
      ...mapActions('task/', [
        'saveTaskSchemList',
      ]),
      async getDraftPipelineTree(isNeedRefresh = false) {
        const draftTplData = await this.getDraftVersionData({
            templateId: this.templateId,
            common: this.common,
            space_id: this.spaceId,
        });
        const { pipeline_tree: pipelineTree, ...draftInfo } = draftTplData.data;
        if (isNeedRefresh) {
          this.onRefreshVersionList(draftInfo);
        }
        this.lastedPipelineTree = tools.deepClone(pipelineTree);
        this.compVersion = null;
        this.addDeletedSubprocessIds(draftTplData.data.deleted_subprocess_ids);
        this.setPipelineTree(pipelineTree);
        this.isChangeTplVersionTime = new Date().getTime();
        // 草稿版本需要构造 subprocess_info
        this.buildSubprocessInfoFromTree(pipelineTree);
      },
      /**
       * 查询每个子流程模板的最新版本和名称，构造 subprocess_info 数组
       */
      async buildSubprocessInfoFromTree(pipelineTree) {
        if (!pipelineTree || !pipelineTree.activities) {
          this.constructedSubprocessInfo = [];
          return;
        }
        const { activities } = pipelineTree;
        const subProcessNodes = Object.values(activities)
          .filter(act => act.type === 'SubProcess' && act.template_id && !this.isDeletedSubprocess(act.template_id));
        if (subProcessNodes.length === 0) {
          this.constructedSubprocessInfo = [];
          return;
        }
        const uniqueTemplateIds = [...new Set(subProcessNodes.map(n => n.template_id))];
        const templateDataMap = {};
        try {
          const res = await this.batchGetTemplateVersion({
            templateIds: uniqueTemplateIds.join(','),
            spaceId: this.space_id || this.$store.state.template.spaceId,
          });
          if (res.result) {
            res.data.forEach((item) => {
              templateDataMap[item.template_id] = {
                name: item.name,
                version: item.version,
              };
            });
          }
        } catch (e) {
          console.error(e);
        }
        // 构造 subprocess_info
        this.constructedSubprocessInfo = subProcessNodes.map((node) => {
          const tplData = templateDataMap[node.template_id] || {};
          const latestVersion = tplData.version || '';
          return {
            subprocess_template_id: String(node.template_id),
            subprocess_node_id: node.id,
            version: node.version || '',
            always_use_latest: node.always_use_latest || false,
            expired: latestVersion ? node.version !== latestVersion : false,
            subprocess_template_name: tplData.name || '',
          };
        });
        // 同步画布节点的小红点状态
        this.syncCanvasSubflowHasUpdated();
      },
      /**
       * 根据当前有效的 subprocess_info 更新画布上子流程节点的小红点 (hasUpdated)
       */
      syncCanvasSubflowHasUpdated() {
        const { processCanvas } = this.$refs;
        if (!processCanvas) return;
        const subprocessInfo = (!this.isEnableVersionManage || this.compVersion === this.latestedVersion)
          ? this.subprocess_info
          : this.constructedSubprocessInfo;
        if (!subprocessInfo) return;
        subprocessInfo.forEach((item) => {
          processCanvas.onUpdateNodeInfo(item.subprocess_node_id, { hasUpdated: item.expired });
        });
      },
      // 判断是否开启版本管理
      async checkoutSpace(spaceId) {
        try {
          const res = await this.getNotAuthSpaceConfig();
          if (!res.data.flow_versioning || !spaceId) {
            this.isEnableVersionManage = false;
            return;
          }
          const { name } = res.data.flow_versioning;
          const result = await this.checkSpaceConfig({ id: spaceId, name });
          this.isEnableVersionManage = result.data.value === 'true';
        } catch (error) {
          this.isEnableVersionManage = false;
        }
      },
      // 判断空间插件配置是否为白名单模式
      async checkPluginScope(spaceId) {
        try {
          if (!spaceId) {
            this.isPluginScopeHidden = false;
            return;
          }
          const resp = await this.getSpacePluginConfig({ space_id: spaceId, config_name: 'space_plugin_config' });
          const defaultConfig = resp?.data?.value?.default || {};
          this.isPluginScopeHidden = defaultConfig.mode === 'allow_list';
        } catch (error) {
          this.isPluginScopeHidden = false;
        }
      },
      // 轮询更新token
      pollingToken() {
        this.pollingTimer = setTimeout(async () => {
          clearTimeout(this.pollingTimer);
          await this.updateToken();
          this.pollingToken();
        }, 1000 * 60 * 5);
      },
      async initData() {
        this.initTemplateData();
        // 获取流程内置变量
        this.getSystemVars();
        this.templateDataLoading = true;
        if (['edit', 'clone', 'view'].includes(this.type)) {
          await this.getTemplateData();
          // 加载标准插件列表
          this.getSingleAtomList();
          // 获取快照列表
          this.snapshoots = this.getTplSnapshoots();
        } else {
          let name = `new${moment.tz(this.timeZone).format('YYYYMMDDHHmmss')}`;
          if (this.common) {
            if (window.TIMEZONE) {
              name = `new${moment.tz(window.TIMEZONE).format('YYYYMMDDHHmmss')}`;
            } else {
              // 无时区的公共流程使用本地的时间
              name = `new${moment().format('YYYYMMDDHHmmss')}`;
            }
          }
          this.setTemplateName(name);
          this.templateDataLoading = false;
        }
        // 轮询更新token
        if (!this.isAdmin && !this.isCurSpaceSuperuser) {
          this.pollingToken();
        }
      },
      /**
       * 加载标准插件列表
       */
      async getSingleAtomList() {
        this.singleAtomListLoading = true;
        try {
          const params = {
            space_id: this.spaceId,
          };
          const data = await this.loadSingleAtomList(params);
          // 内置插件
          const atomList = [];
          data.forEach((item) => {
            if (['subcanvas_plugin', 'subprocess_plugin'].includes(item.code)) {
              return;
            }
            const atom = atomList.find(atom => atom.code === item.code);
            if (atom) {
              atom.list.push(item);
            } else {
              const { code, desc, name, group_name, group_icon, sort_key_group_en } = item;
              atomList.push({
                code,
                desc,
                name,
                group_name,
                group_icon,
                type: group_name,
                list: [item],
                sort_key_group_en,
              });
            }
          });
          this.atomList = this.handleAtomVersionOrder(atomList);
          this.handleAtomGroup(tools.deepClone(this.atomList));
          this.markNodesPhase();
          this.setNodesBaseAttrs();
        } catch (e) {
          console.log(e);
        } finally {
          this.singleAtomListLoading = false;
        }
      },
      async getProjectBaseInfo() {
        this.projectInfoLoading = true;
        try {
          const resp = await this.loadProjectBaseInfo();
          this.setProjectBaseInfo(resp.data);
          // this.getSubflowList()
        } catch (e) {
          console.log(e);
        } finally {
          this.projectInfoLoading = false;
        }
      },
      /**
       * 获取模板详情
       */
      async getTemplateData() {
        try {
          const data = {
            templateId: this.templateId,
            common: this.common,
          };
          const templateData = await this.loadTemplateData(data);
          await this.checkoutSpace(templateData.space_id);
          this.checkPluginScope(templateData.space_id);
          this.lastedPipelineTree = tools.deepClone(templateData.pipeline_tree);
          // 保存最新版本的流程树数据
          this.tplActions = templateData.auth;
          if (this.type === 'clone') {
            templateData.name = `${templateData.name.slice(0, STRING_LENGTH.TEMPLATE_NAME_MAX_LENGTH - 6)}_clone`;
          }
          if (this.type === 'clone' && !this.common) {
            templateData.description = templateData.desc;
            templateData.notify_config = {};
            templateData.triggers = [];
            templateData.webhook_configs = [];
            templateData.enable_webhook = false;
          }
          this.latestedVersion = templateData.version;
          this.tplSpaceId = templateData.space_id;
          this.tplSnapshotId = templateData.snapshot_id;
          this.setTemplateData(templateData);
          this.setSpaceId(templateData.space_id);
          if (this.$route.params.isVersionManageQuitMock) {
            this.getDraftPipelineTree();
            return;
          }
          if (this.isEnableVersionManage) {
            const res = await this.getTemplateVersionSnapshotList({ template_id: this.templateId, space_id: this.spaceId });
            const isHaveDraft = res.data.results?.some(item => item.draft) ?? false;
            if (isHaveDraft) {
              this.getDraftPipelineTree();
              return;
            }
            this.compVersion = templateData.version;
          } else {
            this.compVersion = templateData.version;
          }
        } catch (e) {
          if (e.status === 404) {
            this.$router.push({ name: 'notFoundPage' });
          }
          console.log(e);
        } finally {
          this.templateDataLoading = false;
        }
      },
      /**
       * 新增节点时取输入参数配置项
       * 优先取 store 里已保存的
       */
      async getSingleAtomConfig(location) {
        const code = location.atomId;
        const { version } = location;
        const atomConfig = this.atomConfig[code];
        if (atomConfig && atomConfig[version]) {
          this.addSingleAtomActivities(location, atomConfig[version]);
          return;
        }
        // 接口获取最新配置信息
        this.atomConfigLoading = true;
        try {
          await this.loadAtomConfig({ atom: code, version, space_id: this.spaceId });
          const config = this.atomConfig[code] && this.atomConfig[code][version];
          if (config) {
            this.addSingleAtomActivities(location, config);
          }
        } catch (e) {
          console.log(e);
        } finally {
          this.atomConfigLoading = false;
        }
      },
      /**
       * 加载子流程输入参数表单及配置项
       */
      async getSubflowConfig(location) { // get subflow constants and add node
        try {
          const params = {
            template_id: location.atomId,
            scheme_id_list: [],
            version: '',
          };
          if (this.common || location.tplSource === 'common') {
            params.template_source = 'common';
          }
          const res = await this.loadSubflowConfig(params);
          const constants = tools.deepClone(res.data.pipeline_tree.constants);
          const activity = tools.deepClone(this.activities[location.id]);
          Object.keys(constants).forEach(async (key) => {
            const form = constants[key];
            const { name, atom, tagCode, classify } = atomFilter.getVariableArgs(form);
            // 全局变量版本
            const version = form.version || 'legacy';
            if (!atomFilter.isConfigExists(atom, version, this.atomConfig)) {
              await this.loadAtomConfig({ name, atom, classify, version, space_id: this.spaceId });
            }
            const atomConfig = this.atomConfig[atom][version];
            let currentFormConfig = tools.deepClone(atomFilter.formFilter(tagCode, atomConfig));

            if (currentFormConfig) {
              if (form.is_meta || currentFormConfig.meta_transform) {
                currentFormConfig = currentFormConfig.meta_transform(form.meta || form);
                if (!form.meta) {
                  form.value = currentFormConfig.attrs.value;
                }
              }
            }
          });
          activity.constants = constants || {};
          this.setActivities({ type: 'edit', location: activity });
        } catch (e) {
          console.log(e);
        }
      },
      /**
       * 加载系统内置变量
       */
      async getSystemVars() {
        try {
          this.systemVarsLoading = true;
          const result = await this.loadInternalVariable();
          const internalVariable = { ...result.data };
          this.setInternalVariable(internalVariable);
        } catch (e) {
          console.log(e);
        } finally {
          this.systemVarsLoading = false;
        }
      },
      /**
       * 加载模板标签列表
       */
    //   async getTemplateLabelList() {
    //     try {
    //       this.templateLabelLoading = true;
    //       const res = await this.getProjectLabelsWithDefault(this.projectId);
    //       this.templateLabels = res.data;
    //     } catch (e) {
    //       console.log(e);
    //     } finally {
    //       this.templateLabelLoading = false;
    //     }
    //   },
      checkDirtyData() {
        const ins = new DealVarDirtyData(this.constants);
        const illegalKeys = ins.checkKeys();
        if (illegalKeys.length) {
          const h = this.$createElement;
          this.$bkInfo({
            extCls: 'var-dirty-data-dialog',
            width: 500,
            okText: this.$t('清除'),
            subHeader: h(
              'p',
              { style: {} },
              [
                this.$t('自定义变量中存在系统变量/项目变量的key，需要清除后才能保存，是否一键清除？(可通过【模版数据-constants】进行确认)'),
                h(
                  'p',
                  { style: { marginTop: '10px' } },
                  [this.$t('问题变量有：'), illegalKeys.join(',')]
                ),
              ]
            ),
            confirmFn: async () => {
              const constants = ins.handleIllegalKeys();
              this.setConstants(constants);
              await this.saveTemplate();
            },
          });
          return true;
        }
        return false;
      },
      // 处理保存后的页面跳转逻辑
      handleSaveRedirect(templateId) {
        if (this.type === 'clone' && !this.common) {
          this.$router.replace({
            name: 'templatePanel',
            params: { type: 'view', templateId },
            query: { ...this.$route.query, templateId },
          });
          return;
        }
        // 如果开启版本管理，直接刷新草稿数据
        if (this.isEnableVersionManage) {
          this.getDraftPipelineTree();
          return;
        }
        // 保存后需要切到查看模式(查看执行方案时不需要)
        if (this.initType === 'view') {
          // 从查看模式进入编辑，保存后返回上一页
          this.$router.back();
          this.initData();
        } else {
          // 从编辑模式保存，跳转到查看模式
          this.$router.replace({
            name: 'templatePanel',
            params: { type: 'view' },
            query: Object.assign({ templateId }, this.$route.query),
          });
          this.initType = 'view';
        }
      },
      /**
       * 保存流程模板
       */
      async saveTemplate() {
        if (this.templateSaving || this.createTaskSaving) return;
        // 检查全局变量是否存在脏数据
        const hasDirtyData = this.checkDirtyData();
        if (hasDirtyData) return;

        const templateId = this.type === 'edit' ? this.templateId : undefined;
        if (this.saveAndCreate) {
          this.createTaskSaving = true;
        } else {
          this.templateSaving = true;
        }
        try {
          const resp = await this.saveTemplateData({
            cloneSourceId: this.type === 'clone' && !this.common ? this.templateId : undefined,
            templateId,
            common: this.common,
            spaceId: this.spaceId,
            version: this.compVersion,
          });
          if (!resp.result) {
            // 前端校验返回数据包含errorId，此时采用message消息提醒
            if ('errorId' in resp) {
              this.$bkMessage({
                message: resp.message,
                theme: 'error',
                ellipsisLine: 2,
                ellipsisCopy: true,
                delay: 10000,
              });
              this.isParallelGwErrorMsg = resp.message;
              this.validateConnectFailList.push(resp.errorId);
            }
            return;
          }
          if (window.parent) {
            window.parent.postMessage({ eventName: 'bk-flow-save-template', data: cloneDeepWith(resp.data) }, '*');
          }
          const { data } = resp;
          this.tplActions = data.auth;
          this.$bkMessage({
            message: i18n.t('保存成功'),
            theme: 'success',
          });
          this.tplInfoAndVarChange = false;
          this.isTemplateDataChanged = false;
          if (this.type !== 'edit') {
            this.saveTempSnapshoot(data.id);
            this.allowLeave = true;
          }
          if (this.type === 'new' || (this.type === 'clone' && this.common)) {
            // 普通克隆保存后直接进入查看页，进入编辑时再计数
            const tabQuerydata = {
              user: this.username,
              id: this.common ? 'common' : this.projectId,
              tpl: data.id,
            };
            tplTabCount.setTab(tabQuerydata, 'add');
          }
          if (this.templateMocking) {
            this.$router.push({
              name: 'templateMock',
              params: {
                templateId: data.id,
              },
              query: { ...this.$route.query, templateId: data.id },
            });
          } else if (this.createTaskSaving) {
            // 保存并创建任务，跳转到任务创建页面
            this.goToTaskUrl(data.id);
          } else {
            // 普通保存，处理页面跳转逻辑
            this.handleSaveRedirect(data.id);
          }
        } catch (e) {
          console.log(e);
        } finally {
          this.saveAndCreate = false;
          this.pid = undefined;
          this.templateSaving = false;
          this.createTaskSaving = false;
        }
      },
      /**
       * 更新普通任务节点配置详情
       * @param {Object} location 节点对象
       * @param {Array} config 节点输入参数配置项
       */
      addSingleAtomActivities(location, config) {
        const data = {};
        const defaultValue = atomFilter.getFormItemDefaultValue(config);
        config.forEach((item) => {
          data[item.tag_code] = {
            hook: false,
            value: defaultValue[item.tag_code],
          };
        });
        const activities = tools.deepClone(this.activities[location.id]);
        activities.component.data = data;
        this.setActivities({ type: 'edit', location: activities });
      },
      /**
       * 插件列表按照版本号递增排序，legacy 置为最前
       */
      handleAtomVersionOrder(atomList) {
        return atomList.map((atom) => {
          const index = atom.list.findIndex(item => item.version === 'legacy');
          const list = atom.list.slice(0);
          const legacyList = [];
          if (index > -1) {
            legacyList.push(list[index]);
            list.splice(index, 1);
          }
          if (list.length > 1) {
            list.sort((a, b) => a.version.localeCompare(b.version));
          }
          return {
            ...atom,
            list: legacyList.concat(list),
          };
        });
      },
      /**
       * 标准插件分组
       */
      handleAtomGroup(data) {
        const grouped = [];
        data.forEach((item) => {
          const group = grouped.find(atom => atom.type === item.type);
          if (group) {
            group.list.push(item);
          } else {
            const { type, group_name, group_icon, sort_key_group_en } = item;
            grouped.push({
              group_name,
              group_icon,
              type,
              sort_key_group_en,
              list: [item],
            });
          }
        });
        grouped.sort((g1, g2) => {
          if (g1.sort_key_group_en < g2.sort_key_group_en) {
            return -1;
          }
          if (g1.sort_key_group_en > g2.sort_key_group_en) {
            return 1;
          }
          return 0;
        });
        this.atomTypeList.tasknode = grouped;
      },
      // 获取节点与变量的依赖关系
      async getNodeVariableCitedData() {
        try {
          const constants = { ...this.internalVariable, ...this.constants };
          const data = {
            activities: this.activities,
            gateways: this.gateways,
            constants,
          };
          const resp = await this.getVariableCite(data);
          if (!resp.result) return;
          const variableCited = resp.data.defined;
          const nodeCitedInfo = Object.keys(variableCited).reduce((acc, key) => {
            const values = variableCited[key];
            const nodeInfo = constants[key];
            if (nodeInfo.source_type === 'component_outputs') {
              const outputIds = Object.keys(nodeInfo.source_info) || [];
              outputIds.forEach((nodeId) => {
                if (!(nodeId in acc)) {
                  acc[nodeId] = {
                    input: [],
                    output: [],
                  };
                }
                acc[nodeId].output.push(key);
              });
            } else {
              values.activities.forEach((nodeId) => {
                if (!(nodeId in acc)) {
                  acc[nodeId] = {
                    input: [],
                    output: [],
                  };
                }
                acc[nodeId].input.push(key);
              });
            }
            return acc;
          }, {});
          // 去重
          Object.keys(nodeCitedInfo).forEach((key) => {
            const values = nodeCitedInfo[key];
            values.input = [...new Set(values.input)];
            values.output = [...new Set(values.output)];
          });
          this.nodeVariableInfo = nodeCitedInfo;
        } catch (e) {
          console.log(e);
        }
      },
      /**
       * 打开节点配置面板
       * @param {String} id 节点uuid
       */
      showConfigPanel(id) {
        this.isNodeConfigPanelShow = true;
        this.idOfNodeInConfigPanel = id;
      },
      /**
       * 关闭节点配置面板
       */
      closeConfigPanel(openVariablePanel) {
        this.isNodeConfigPanelShow = false;
        this.idOfNodeInConfigPanel = '';
        this.backToVariablePanel = false;
        this.isNotExistAtomOrVersion = false;
        if (openVariablePanel) {
          this.onChangeSettingPanel('globalVariableTab');
        }
      },
      /**
       * 设置流程模板为修改状态
       */
      templateDataChanged(changeLocation = '') {
        this.isTemplateDataChanged = true;
        if (['tabTemplateConfig', 'tabGlobalVariables'].includes(changeLocation)) {
          this.tplInfoAndVarChange = true;
        }
      },
      /**
       * 任务节点校验
       * 校验项包含：标准插件类型，节点名称，输入参数
       * @return isAllValid {Boolean} 节点是否合法
       */
      validateAtomNode() {
        let isAllValid = true;
        const errorId = [];
        this.typeOfNodeNameEmpty = '';
        Object.keys(this.activities).forEach((id) => {
          let isNodeValid = true;
          const node = this.activities[id];
          if (node.type === 'ServiceActivity') {
            if (!node.name) { // 节点名称为空
              isNodeValid = false;
              this.typeOfNodeNameEmpty = 'serviceActivity';
            }
            if (node.component.code) {
              if (!this.validateAtomInputForm(node.component)) {
                isNodeValid = false; // 输入参数校验不通过
              }
            } else {
              isNodeValid = false; // 节点标准插件类型为空
            }
          } else if (node.type === 'SubCanvas') {
            // 循环容器节点：不需要 template_id，仅校验名称
            if (!node.name) {
              isNodeValid = false;
            }
          } else { // @todo 子流程节点只校验名称和模板id，输入参数未校验
            if (this.isDeletedSubprocess(node.template_id)) {
              isNodeValid = false;
            } else if (!node.name || node.template_id === undefined) {
              isNodeValid = false;
              this.typeOfNodeNameEmpty = 'subProcess';
            }
          }
          if (!isNodeValid) {
            isAllValid = false;
            errorId.push(node.id);
            this.markInvalidNode(id);
          }
        });
        if (!isAllValid) {
          const message = this.getNodeErrorMessage();
          if (errorId.length) {
            this.validateConnectFailList.push(...errorId);
          }
          this.$bkMessage({
            message,
            theme: 'error',
            ellipsisLine: 2,
            ellipsisCopy: true,
            delay: 10000,
          });
        }
        return isAllValid;
      },
      /**
       * 校验输入参数是否满足标准插件配置文件正则校验
       * @param {Object} component 普通任务节点 component 字段
       */
      validateAtomInputForm(component) {
        const { code, data, version } = component;
        if (!data) return false;
        if (this.atomConfig[code] && this.atomConfig[code][version]) {
          const config = this.atomConfig[code][version];
          const formData = {};
          Object.keys(data).forEach((key) => {
            formData[key] = data[key].value;
          });
          return this.checkAtomData(config, formData);
        }
        return true;
      },
      /**
       * 校验节点输入参数
       * @param {Array} config 标准插件配置项
       * @param {Object} formData 输入参数表单值
       */
      checkAtomData(config, formData) {
        let isValid = true;
        const formObj = {
          // tag 组件的内置方法，未渲染 vue 组件时，在外层提供
          get_tag_value(path, data = formData) {
            const tag = path[0];
            if (!(tag in data)) {
              throw new Error(this.$t('表单值中不存在 {0} 属性', [tag]));
            }
            if (path.length === 1) {
              return tools.deepClone(data[tag]);
            }
            return this.get_tag_value(path.slice(1), data[tag]);
          },
        };
        config.forEach((item) => {
          const { tag_code, type, attrs } = item;
          const value = formData[tag_code];
          if (type === 'combine') {
            if (typeof value === 'object' && !this.checkAtomData(attrs.children, value)) { // 勾选为全局变量的 combine 不校验 value
              isValid = false;
            }
          } else {
            if (attrs.validation && attrs.validation.length) {
              attrs.validation.forEach((item) => {
                if (item.type === 'required') {
                  if (tools.isEmpty(value)) {
                    isValid = false;
                  }
                }
                if (item.type === 'regex') {
                  const reg = new RegExp(item.args);
                  if (!reg.test(value)) {
                    isValid = false;
                  }
                }
                if (item.type === 'custom') {
                  if (!/^\${[^${}]+}$/.test(value)) { // '${xxx}'格式的值不校验
                    const validateInfo = item.args.call(formObj, value, formData);
                    if (!validateInfo.result) {
                      isValid = false;
                    }
                  }
                }
              });
            }
          }
        });
        return isValid;
      },
      getNodeErrorMessage() {
        if (this.hasDeletedSubprocess) {
          return i18n.t('该子流程已删除，请重新选择或移除该节点');
        }
        if (this.typeOfNodeNameEmpty) {
          return this.typeOfNodeNameEmpty === 'serviceActivity' ? i18n.t('请选择节点的插件类型') : i18n.t('请选择节点的子流程');
        }
        return this.isParallelGwErrorMsg || i18n.t('任务节点参数错误，请点击错误节点查看详情');
      },
      /**
       * 参数错误节点标记为红色
       */
      markInvalidNode(id) {
        this.onUpdateNodeInfo(id, { status: 'FAILED' });
      },
      /**
       * 添加节点icon，code基础属性
       */
      setNodesBaseAttrs() {
        this.locations.forEach((location) => {
          if (location.type === 'tasknode') {
            let icon; let group; let code;
            const nodeConfig = this.activities[location.id];
            if (nodeConfig && nodeConfig.component.code === 'remote_plugin') {
              icon = location.group_icon;
              group = location.group_name;
              code = nodeConfig.name;
            } else {
              const atom = this.atomList.find(item => nodeConfig && nodeConfig.component.code === item.code);
              if (atom) {
                icon = atom.group_icon;
                group = atom.group_name;
                code = atom.code;
              }
            }
            const data = { icon, code, group };
            Object.assign(location, data);
            this.onUpdateNodeInfo(location.id, data);
          }
        });
      },
      /**
       * 标记任务节点的生命周期
       */
      markNodesPhase() {
        this.canvasData.forEach((node) => {
          if (node.type === 'task') {
            let atom = '';
            this.atomList.some((group) => {
              let result = false;
              if (group.code === node.component.code) {
                result = group.list.some((item) => {
                  if (item.version === (node.component.version || 'legacy')) {
                    atom = item;
                    result = true;
                  }
                  return result;
                });
              }
              return result;
            });
            if (atom && [1, 2].includes(atom.phase)) {
              this.onUpdateNodeInfo(node.id, { phase: atom.phase });
            }
          }
        });
      },
      /**
       * 查找节点location
       */
      getLocationById(id) {
        let loc = this.locations.find(item => item.id === id);
        if (loc) return loc;
        const activitiesList = Object.values(this.activities);
        for (const act of activitiesList) {
          if (act.type !== 'SubCanvas' || !act.pipeline || !act.pipeline.location) continue;
          loc = act.pipeline.location.find(item => item.id === id);
          if (loc) return loc;
        }
        return undefined;
      },
      /**
       * 判断节点是否在循环分组内
       */
      isNodeInLoopGroup(id) {
        if (this.locations.some(item => item.id === id)) return false;
        const activitiesList = Object.values(this.activities);
        for (const act of activitiesList) {
          if (act.type !== 'SubCanvas' || !act.pipeline || !act.pipeline.location) continue;
          if (act.pipeline.location.some(item => item.id === id)) return true;
        }
        return false;
      },
      /**
       * 查找activity数据
       */
      getActivityById(id) {
        if (this.activities[id]) return this.activities[id];
        const activitiesList = Object.values(this.activities);
        for (const act of activitiesList) {
          if (act.type !== 'SubCanvas' || !act.pipeline || !act.pipeline.activities) continue;
          if (act.pipeline.activities[id]) return act.pipeline.activities[id];
        }
        return undefined;
      },
      /**
       * 打开节点配置面板
       */
      async onShowNodeConfig(id) {
        // 判断节点配置的插件是否存在
        const nodeConfig = this.getActivityById(id);
        const isDefaultPlugin = nodeConfig && nodeConfig.component ? !['remote_plugin', 'uniform_api'].includes(nodeConfig.component.code) : true ;
        if (nodeConfig && nodeConfig.type === 'ServiceActivity' && nodeConfig.name && isDefaultPlugin) {
          let atom = true;
          atom = this.atomList.find(item => item.code === nodeConfig.component.code);
          this.isNotExistAtomOrVersion = false;
          if (!atom) {
            this.isNotExistAtomOrVersion = true;
          } else {
            const matchResult = atom.list.find(item => item.version === nodeConfig.component.version);
            this.isNotExistAtomOrVersion = !matchResult;
          }
        }
        // 点击节点时，清除校验异常状态
        const index = this.validateConnectFailList.findIndex(val => val === id);
        if (index > -1) {
          this.validateConnectFailList.splice(index, 1);
        }
        // 获取节点信息
        const location = this.getLocationById(id);
        if (location && ['tasknode', 'task', 'subflow', 'SubCanvas'].includes(location.type)) {
          // 设置第三方插件缓存
          const nodeConfig = this.getActivityById(id);
          // 远程插件且未缓存
          if (nodeConfig.component
            && nodeConfig.component.code === 'remote_plugin'
            && !this.thirdPartyList[id]) {
            const resp = await this.loadPluginServiceMeta({ plugin_code: nodeConfig.component.data.plugin_code.value });
            // 第三方插件是否存在
            if (!resp.result && resp.message.indexOf('404') > -1) {
              this.isNotExistAtomOrVersion = true;
              this.showConfigPanel(id);
              return;
            }
            const { code, versions, description } = resp.data;
            const versionList = versions.map(version => ({ version }));
            const { data } = nodeConfig.component;
            let version = data && data.plugin_version;
            version = version && version.value;
            const group = {
              code,
              list: versionList,
              version,
              desc: description,
            };
            // 第三方插件版本是否存在
            if (versions.includes(version)) {
              this.thirdPartyList[id] = group;
            } else {
              this.isNotExistAtomOrVersion = true;
            }
          }
          // api插件是否存在
          const { code, api_meta, version } = nodeConfig.component || {};
          if (code === 'uniform_api' && !this.apiExistMap[id]) {
            // eslint-disable-next-line camelcase
            const { uniform_api_plugin_version: savedPluginVersion } = nodeConfig.component.data || {};
            const pluginVersion = savedPluginVersion?.value
              || api_meta.plugin_version
              || version;
            const resp = await this.loadUniformApiMeta({
              templateId: this.templateId,
              spaceId: this.spaceId,
              meta_url: api_meta.meta_url,
              ...this.scopeInfo,
              meta_url_template: api_meta.meta_url_template,
              source_key: api_meta.source_key,
              version: pluginVersion,
              api_name: api_meta.api_key,
            });
            if (resp.result) {
              this.apiExistMap[id] = { code, version: pluginVersion };
            }
            this.isNotExistAtomOrVersion = !resp.result;
          }
          this.showConfigPanel(id);
        }
      },
      // 流程透视
      onTogglePerspective(val) {
        this.isPerspective = val;
        if (val) {
          // 获取节点与变量的依赖关系
          this.getNodeVariableCitedData();
        }
      },
      /**
       * 自动排版
       */
      async onFormatPosition() {
        const canvasData = {
          locations: this.locations,
          activities: this.activities,
          gateways: this.gateways,
          start_event: this.start_event,
          end_event: this.end_event,
          lines: this.lines,
        };
        const validateMessage = validatePipeline.isNodeLineNumValid(canvasData);
        if (!validateMessage.result) {
          this.$bkMessage({
            message: validateMessage.message,
            theme: 'error',
            ellipsisLine: 2,
            ellipsisCopy: true,
            delay: 10000,
          });
          return;
        }
        if (this.canvasDataLoading) {
          return;
        }
        this.canvasDataLoading = true; // @todo 支持画布单独loading
        try {
          const { ACTIVITY_SIZE, EVENT_SIZE, GATEWAY_SIZE, START_POSITION } = NODES_SIZE_POSITION;
          const pipelineTree = this.getPipelineTree();
          const canvasEl = document.querySelector('.x6-graph');
          const width = canvasEl.offsetWidth - 200;
          const res = await this.getLayoutedPipeline({
            canvas_width: width,
            pipeline_tree: pipelineTree,
            activity_size: ACTIVITY_SIZE,
            event_size: EVENT_SIZE,
            gateway_size: GATEWAY_SIZE,
            start: START_POSITION,
          });
          if (res.result) {
            this.setPipelineTree(res.data.pipeline_tree);
            this.$nextTick(() => {
              this.$refs.processCanvas.resetCells();
              this.$bkMessage({
                message: this.$t('排版完成，原内容在本地快照中'),
                theme: 'success',
              });
            });
          }
        } catch (e) {
          console.log(e);
        } finally {
          this.canvasDataLoading = false;
        }
      },
      /**
       * 节点变更(添加、删除、编辑)
       * @param {String} changeType 变更类型,添加、删除、编辑
       * @param {Object} location 节点 location 字段
       */
      async onLocationChange(type, node, isGroupInner = false, groupParentId = undefined) {
        if (!node) return;
        const { id, data } = node;
        const typeMap = {
          task: 'tasknode',
          subflow: 'subflow',
          start: 'start',
          end: 'end',
          SubCanvas: 'SubCanvas',
        };
        const normalizedType = data.type === 'tasknode' ? 'task' : data.type;
        const location = {
          id,
          ...data,
          type: typeMap[normalizedType] ?? normalizedType.split('-').join(''),
          ...node.position(),
          ...node.size(),
        };
        if (data?.oldSouceId) {
          location.oldSouceId = data.oldSouceId;
        }
        if (node.getParent()) {
          location.parent = node.getParent().id;
        } else if (groupParentId) {
          // 删除节点时画布已先移除，getParent() 返回 null，使用传入的 groupParentId
          location.parent = groupParentId;
        }
        let { apiMeta } = data;
        // 判断节点是否在循环容器内部
        const isInLoopGroup = isGroupInner || (location.parent && this.activities[location.parent]?.type === 'SubCanvas');
        if (!isInLoopGroup) {
          this.setLocation({ type, location });
        }
        // 节点编辑时只更新position不更新activities
        if (type === 'edit') return;
        switch (normalizedType) {
          case 'task':
          case 'subflow':
            // 循环容器内的节点由syncLoopGroupInnerNodes写入嵌套pipelineTree
            if (isInLoopGroup) return;
            // 添加任务节点
            if (type === 'add' && location.atomId) {
              if (location.type === 'tasknode') {
                if (location.atomId === 'uniform_api') {
                  apiMeta = JSON.parse(apiMeta);
                  const resp = await this.loadUniformApiMeta({
                    templateId: this.templateId,
                    spaceId: this.spaceId,
                    meta_url: apiMeta.meta_url,
                    ...this.scopeInfo,
                    meta_url_template: apiMeta.meta_url_template,
                    source_key: apiMeta.source_key,
                    version: apiMeta.version,
                    api_name: apiMeta.api_key,
                  });
                  const { url, methods, version, credential_key: credentialKey } = resp.data;
                  const method = methods.length === 1 ? methods[0] : ''; // 请求方法只有一个时，默认选中
                  location.data = {
                    uniform_api_plugin_method: {
                      hook: false,
                      value: method,
                    },
                    uniform_api_plugin_url: {
                      hook: false,
                      value: url,
                    },
                  };
                  // 如果detail meta返回了credential_key，将其组装为uniform_api_plugin_credential_key
                  if (credentialKey) {
                    location.data.uniform_api_plugin_credential_key = {
                      hook: false,
                      value: credentialKey,
                    };
                  }
                  // 使用meta API返回的version，如果没有则使用默认值
                  location.version = version || 'v2.0.0';
                  location.api_meta = apiMeta;
                } else if (location.atomId === 'remote_plugin') {
                  const resp = await this.loadPluginServiceMeta({ plugin_code: location.name });
                  if (!resp.result) return;
                  const versionList = resp.data.versions;
                  location.version = versionList[versionList.length - 1];
                  location.data = {
                    plugin_code: {
                      hook: false,
                      value: location.name,
                    },
                    plugin_version: {
                      hook: false,
                      value: location.version,
                    },
                  };
                } else {
                  const atoms = this.atomList.find(item => item.code === location.atomId).list;
                  // @todo 需要确认插件最新版本的取值逻辑，暂时取最后一个
                  const lastVersionAtom = atoms[atoms.length - 1];
                  const { version } = lastVersionAtom;
                  location.version = version;
                }
                this.setActivities({ type: 'add', location });
                this.getSingleAtomConfig(location);
              } else {
                this.setActivities({ type: 'add', location });
                this.getSubflowConfig(location);
              }
              return;
            }
            this.setActivities({ type, location });
            break;
          case 'branch-gateway':
          case 'parallel-gateway':
          case 'converge-gateway':
          case 'conditional-parallel-gateway':
            if (isInLoopGroup) return;
            // 添加语法标识
            location.parseLang = this.spaceRelatedConfig.gateway_expression;
            this.setGateways({ type, location });
            break;
          case 'start':
            if (!isGroupInner) {
              this.setStartpoint({ type, location });
            } else {
              // 循环容器内的开始节点：同步更新对应的 SubCanvas 的 pipeline.start_event
              const parentId = location.parent;
              if (parentId && this.activities[parentId] && this.activities[parentId].type === 'SubCanvas') {
                const loopAct = this.activities[parentId];
                if (!loopAct.pipeline) {
                  // 初始化 pipeline
                  this.setActivities({
                    type: 'edit',
                    location: {
                      ...loopAct,
                      pipeline: {
                        activities: {},
                        constants: {},
                        flows: {},
                        gateways: {},
                        line: [],
                        location: [],
                        start_event: {},
                        end_event: {},
                        outputs: [],
                      },
                    },
                  });
                }
                if (type === 'add') {
                  loopAct.pipeline.start_event = {
                    id: location.id,
                    type: 'EmptyStartEvent',
                    incoming: '',
                    outgoing: '',
                    name: location.name || '',
                  };
                } else if (type === 'delete') {
                  loopAct.pipeline.start_event = {};
                }
              }
            }
            break;
          case 'end':
            if (!isGroupInner) {
              this.setEndpoint({ type, location });
            } else {
              const parentId = location.parent;
              if (parentId && this.activities[parentId] && this.activities[parentId].type === 'SubCanvas') {
                const loopAct = this.activities[parentId];
                if (!loopAct.pipeline) {
                  this.setActivities({
                    type: 'edit',
                    location: {
                      ...loopAct,
                      pipeline: {
                        activities: {},
                        constants: {},
                        flows: {},
                        gateways: {},
                        line: [],
                        location: [],
                        start_event: {},
                        end_event: {},
                        outputs: [],
                      },
                    },
                  });
                }
                if (type === 'add') {
                  loopAct.pipeline.end_event = {
                    id: location.id,
                    type: 'EmptyEndEvent',
                    incoming: '',
                    outgoing: '',
                    name: location.name || '',
                  };
                } else if (type === 'delete') {
                  loopAct.pipeline.end_event = {};
                }
              }
            }
            break;
          case 'SubCanvas':
            this.setActivities({ type, location });
            break;
        }
        // 异常节点状态处理
        if (!this.validateConnectFailList.length) return;
        // 删除节点时，清除对应的校验失败节点
        if (type === 'delete') {
          const index = this.validateConnectFailList.findIndex(val => val === location.id);
          if (index > -1) {
            this.validateConnectFailList.splice(index, 1);
            this.isParallelGwErrorMsg = '';
          }
        } else if (type === 'add' && location.type === 'convergegateway') { // 新增汇聚网关时，判断下是否有并行网关校验失败
          this.$nextTick(() => {
            this.checkParallelGwConnect();
          });
        }
      },
      // 检查并行网关/条件并行网关的连线是否包含汇聚网关
      checkParallelGwConnect() {
        const index = this.validateConnectFailList.findIndex((val) => {
          let result = false;
          const gateway = this.gateways[val];
          if (gateway && ['ParallelGateway', 'ConditionalParallelGateway'].includes(gateway.type)) {
            let branchSinkNodes = new Set();
            this.getBranchNodes(gateway.id, '', branchSinkNodes);
            branchSinkNodes = [...branchSinkNodes];
            const { type = '' } = this.gateways[branchSinkNodes[0]];
            result = branchSinkNodes.length === 1 && type === 'ConvergeGateway';
          }
          return result;
        });
        if (index > -1) {
          this.validateConnectFailList.splice(index, 1);
          this.isParallelGwErrorMsg = '';
        }
      },
      /**
       * id 起始节点
       * firstId 分支上首个节点
       * branchSinkNodes 存在分支
       */
      getBranchNodes(id, firstId, branchSinkNodes) {
        const { lines, activities, gateways, end_event } = this;
        const targetIds = lines.reduce((acc, cur) => {
          if (cur.source.id === id) {
            acc.push(cur.target.id);
          }
          return acc;
        }, []);
        if (targetIds.length > 1) {
          if (branchSinkNodes.has(firstId)) {
            branchSinkNodes.delete(firstId);
          }
          // 先获取到所有的分支再去递归查找!
          targetIds.forEach((targetId) => {
            branchSinkNodes.add(targetId);
          });
          targetIds.forEach((targetId) => {
            this.getBranchNodes(targetId, targetId, branchSinkNodes);
          });
        } else if (targetIds.length === 1) {
          const targetId = targetIds[0];
          const curId = firstId ? id : targetId;
          const { incoming = [], type } = activities[curId] || gateways[curId] || {};
          // 如果只有一条分支并且找到了汇聚网关则退出递归
          if (branchSinkNodes.size <= 1 && type === 'ConvergeGateway') {
            branchSinkNodes.delete(firstId);
            branchSinkNodes.add(id);
          } else if (incoming.length <= 1) { // 单条输出
            // 找到结束节点则退出递归
            if (end_event.id === targetId) {
              branchSinkNodes.clear(firstId);
            } else {
              this.getBranchNodes(targetId, firstId || id, branchSinkNodes);
            }
          } else {
            // 如果该节点有多个输入连线则不继续查找
            branchSinkNodes.delete(firstId);
            branchSinkNodes.add(curId);
          }
        }
      },
      /**
       * 连线变更(新增、删除)
       * @param {String} changeType 变更类型，新增、删除
       * @param {Object} line 连线对象
       */
      onLineChange(type, edge) {
        if (!edge) return;
        const { id, source, target, data } = edge;
        const sourceArrow = source.port?.split('_')[1] || '';
        const targetArrow = target.port?.split('_')[1] || '';
        const line = {
          id,
          source: {
            id: source.cell,
            arrow: `${sourceArrow.charAt(0).toUpperCase()}${sourceArrow.slice(1)}`,
          },
          target: {
            id: target.cell,
            arrow: `${targetArrow.charAt(0).toUpperCase()}${targetArrow.slice(1)}`,
          },
        };
        if (data?.conditionInfo) {
          line.condition = data.conditionInfo;
        }
        if (data?.oldSouceId) {
          line.oldSouceId = data.oldSouceId;
        }
        // 添加语法标识
        line.parseLang = this.spaceRelatedConfig.gateway_expression;
        const gatewayInfo = this.gateways[line.source.id];
        if (gatewayInfo) {
          const { parse_lang: parseLang } = gatewayInfo.extra_info || {};
          line.parseLang = parseLang;
        }
        this.setLine({ type, line });
        // 对校验失败节点进行处理
        if (!this.validateConnectFailList.length) return;
        const idList = [line.target.id, line.source.id];
        const nodeList = this.validateConnectFailList.filter(val => idList.includes(val));
        // 新增连线时如果并行网关异常，检查网关的连线是否包含汇聚网关
        if (this.isParallelGwErrorMsg && type === 'add') {
          this.checkParallelGwConnect();
          return;
        }
        // 没有直接修改与问题节点的连线则不进行后续处理
        if (!nodeList || !nodeList.length) return;
        nodeList.forEach((node) => {
          let nodeInfo = this.activities[node] || this.locations[node] || this.gateways[node];
          if (!nodeInfo) {
            nodeInfo = node === this.end_event.id ? this.end_event : {};
            nodeInfo = node === this.start_event.id ? this.start_event : nodeInfo;
          }
          if (nodeInfo.id) {
            const index = this.validateConnectFailList.findIndex(val => val === node);
            this.validateConnectFailList.splice(index, 1);
            this.isParallelGwErrorMsg = '';
          }
        });
      },
      /**
       * 节点位置移动
       */
      onLocationMoveDone(node) {
        const parent = node.getParent();
        const position = parent && parent.isNode()
          ? node.getPosition({ relative: false })
          : node.position();

        this.setLocationXY({
          id: node.id,
          ...position,
        });
      },
      /**
       * 全局变量是否有更新，面板收起的情况下增加、删除变量时在 icon 处显示小红点
       */
      globalVariableUpdate(val) {
        this.isGlobalVariableUpdate = val;
      },
      /**
       * 更新单个节点的信息
       */
      onUpdateNodeInfo(id, data) {
        const location = this.getLocationById(id);
        if (!location) return;
        const isInner = this.isNodeInLoopGroup(id);
        if (isInner) {
          // 节点在循环分组内，更新 pipeline.location
          this.setInnerLocation({ nodeId: id, data });
        } else {
          const updatedLocation = Object.assign(location, data);
          this.setLocation({ type: 'edit', location: updatedLocation });
        }
        let { name } = location;
        let stageName = location.stage_name;
        let displayType = location.type === 'tasknode' ? 'task' : location.type;
        let displayIcon = location.icon;
        let displayCode = location.code;
        let displayGroup = location.group;

        if (isInner) {
          const act = this.getActivityById(id);
          if (act) {
            name = act.name || name;
            stageName = act.stage_name || stageName;
            displayType = act.type === 'SubProcess' ? 'subflow' : 'task';
            if (act.component) {
              if (act.component.code === 'remote_plugin') {
                displayGroup = location.group_name || act.group_name;
                displayCode = act.name || act.component.code;
                displayIcon = location.group_icon || act.group_icon;
              } else {
                const atom = this.atomList.find(item => act.component.code === item.code);
                if (atom) {
                  displayIcon = atom.group_icon;
                  displayGroup = atom.group_name;
                  displayCode = atom.code;
                }
              }
            }
          }
        }
        if (this.$refs.processCanvas) {
          this.$refs.processCanvas.onUpdateNodeInfo(id, {
            ...data,
            name,
            stage_name: stageName,
            group: displayGroup,
            icon: displayIcon,
            code: displayCode,
            type: displayType,
            mode: displayType === 'subflow' ? 'subflow' : (location.type || this.type),
          });
        }
      },
      async jumpToTemplateMock() {
        if (this.isTemplateDataChanged) {
          this.$bkInfo({
            title: this.$t('确定保存流程并去调试?'),
            maskClose: false,
            width: 400,
            confirmLoading: true,
            cancelText: this.$t('取消'),
            confirmFn: async () => {
              try {
                this.templateMocking = true;
                await this.checkNodeAndSaveTemplate();
                this.$router.push({
                  name: 'templateMock',
                  params: {
                    templateId: this.templateId,
                    version: this.compVersion,
                    isEnableVersionManage: this.isEnableVersionManage,
                  },
                });
              } catch (error) {
                console.warn(error);
              } finally {
                this.templateMocking = false;
              }
            },
          });
        } else {
          this.$router.push({
            name: 'templateMock',
            params: {
              templateId: this.templateId,
              version: this.compVersion,
              isEnableVersionManage: this.isEnableVersionManage,
            },
          });
        }
      },
      async onSaveExecuteSchemeClick(isDefault) {
        try {
          this.executeSchemeSaving = true;
          const schemes = this.taskSchemeList.map(item => ({
            id: item.id || undefined,
            data: item.data,
            name: item.name,
          }));
          const resp = await this.saveTaskSchemList({
            template_id: this.templateId,
            schemes,
            isCommon: this.common,
          });
          if (!resp.result) return;
          this.$bkMessage({
            message: i18n.t('方案保存成功'),
            theme: 'success',
          });
          this.isExecuteSchemeDialog = false;
          this.allowLeave = true;
          this.isTemplateDataChanged = false;
          this.isSchemaListChange = false;
          this.isEditProcessPage = !isDefault;
          if (isDefault) {
            this.$refs.taskSelectNode.loadSchemeList();
          }
        } catch (e) {
          console.log(e);
        } finally {
          this.executeSchemeSaving = false;
        }
      },
      goBackViewMode() {
        this.isBackViewMode = true;
        this.$bkInfo({
          ...this.infoBasicConfig,
          confirmFn: () => {
            // 返回查看模式时初始化数据
            this.isTemplateDataChanged = false;
            this.isGlobalVariableUpdate = false;
            this.$router.back();
            this.initData();
          },
        });
      },
      goBackToTplEdit() {
        const { isDefaultSchemeIng, judgeDataEqual } = this.$refs.taskSelectNode;
        const isEqual = isDefaultSchemeIng ? judgeDataEqual() : !this.isSchemaListChange;
        if (isEqual) {
          this.isEditProcessPage = true;
        } else {
          this.$bkInfo({
            ...this.infoBasicConfig,
            confirmFn: () => {
              this.isEditProcessPage = true;
              this.isTemplateDataChanged = false;
            },
          });
        }
      },
      updateTaskSchemeList(val, isChange) {
        this.taskSchemeList = val;
        this.allowLeave = false;
        this.isTemplateDataChanged = isChange;
        this.isSchemaListChange = isChange;
      },
      onClosePreview() {
        this.$refs.taskSelectNode.togglePreviewMode(false);
      },
      onOpenExecuteScheme(val) {
        this.isExecuteScheme = val;
      },
      // 选择侧滑面板
      onChangeSettingPanel(val) {
        this.activeSettingTab = val;
        if (this.isGlobalVariableUpdate && val === 'globalVariableTab') {
          this.isGlobalVariableUpdate = false;
        }
      },
      // 跳转到节点选择页面
      goToTaskUrl(templateId) {
        this.$router.push({
          name: 'taskCreate',
          params: { step: 'selectnode' },
          query: {
            template_id: templateId,
            common: this.common,
            entrance: 'templateEdit',
          },
        });
      },
      // 点击保存模板按钮回调
      async onSaveTemplate(saveAndCreate, pid) {
        if (this.templateSaving || this.createTaskSaving) {
          return;
        }
        this.saveAndCreate = saveAndCreate;
        this.pid = pid;
        this.isMultipleTabCount = tplTabCount.getCount(this.getTplTabData());
        if (this.type === 'edit' && this.isMultipleTabCount > 1) {
          if (!this.isExecuteScheme) {
            this.multipleTabDialogShow = true;
          } else {
            this.isExecuteSchemeDialog = true;
          }
        } else {
          try {
            await this.checkNodeAndSaveTemplate();
          } catch (error) {
            console.warn(error);
          }
        }
      },
      // 校验节点配置
      async checkNodeAndSaveTemplate() {
        // 校验节点数目
        const canvasData = {
          locations: this.locations,
          activities: this.activities,
          gateways: this.gateways,
          start_event: this.start_event,
          end_event: this.end_event,
          lines: this.lines,
        };
        // 校验节点是否被循环容器遮挡
        const overlapResult = validatePipeline.isNodeOverlappedBySubCanvas(canvasData);
        if (!overlapResult.result) {
          this.validateConnectFailList = overlapResult.errorId || [];
          this.$bkMessage({
            message: overlapResult.message,
            theme: 'error',
            ellipsisLine: 2,
            ellipsisCopy: true,
            delay: 10000,
          });
          throw new Error(overlapResult.message);
        }
        // 清空因重叠失败记录的节点,避免status 残留
        this.validateConnectFailList = [];
        const validateMessage = validatePipeline.isNodeLineNumValid(canvasData);
        if (!validateMessage.result) {
          // 获取检验不合格节点
          const validateConnectFailList = [];
          if (validateMessage.errorId) {
            validateConnectFailList.push(...validateMessage.errorId);
          }
          const nodeObject = Object.assign({}, this.activities, this.gateways);
          Object.values(nodeObject).forEach((node) => {
            const outgoing = Array.isArray(node.outgoing) ? node.outgoing.length : node.outgoing;
            if (!node.incoming.length || !outgoing) {
              validateConnectFailList.push(node.id);
            }
          });
          this.validateConnectFailList = validateConnectFailList;
          this.$bkMessage({
            message: validateMessage.message,
            theme: 'error',
            ellipsisLine: 2,
            ellipsisCopy: true,
            delay: 10000,
          });
          throw new Error(validateMessage.message);
        }
        // 节点配置是否错误
        const nodeWithErrors = document.querySelectorAll('.canvas-node-item .failed');
        if (nodeWithErrors && nodeWithErrors.length) {
          this.templateSaving = false;
          this.createTaskSaving = false;
          const message = this.getNodeErrorMessage();
          this.$bkMessage({
            message,
            theme: 'error',
            ellipsisLine: 2,
            ellipsisCopy: true,
            delay: 10000,
          });
          throw new Error(message);
        }
        const isAllNodeValid = this.validateAtomNode();
        if (!isAllNodeValid) {
          throw new Error('validateAtomNode failed');
        }
        if (this.common && this.saveAndCreate && this.pid === undefined) { // 公共流程保存并创建任务，没有选择项目
          this.$refs.templateHeader.setProjectSelectDialogShow();
        } else {
          if (this.isExecuteScheme) {
            if (this.type === 'clone' || this.isTemplateDataChanged) {
              this.isExecuteSchemeDialog = true;
            } else {
              this.isEditProcessPage = false;
            }
          } else {
            await this.saveTemplate();
          }
        }
      },
      // 修改line和location
      onReplaceLineAndLocation(data) {
        this.replaceLineAndLocation(data);
      },
      // 重新获得缓存后，更新 dom data[raw]上绑定的数据
      updateAllNodeInfo() {
        const nodes = this.activities;
        Object.keys(nodes).forEach((node) => {
          this.onUpdateNodeInfo(node, {
            status: '',
            name: nodes[node].name,
            stage_name: nodes[node].stage_name,
            optional: nodes[node].optional,
            error_ignorable: nodes[node].error_ignorable,
            retryable: nodes[node].can_retry || nodes[node].retryable,
            skippable: nodes[node].isSkipped || nodes[node].skippable,
          });
        });
      },
      closeBatchUpdateDialog(updated) {
        this.isBatchUpdateDialogShow = false;
        if (updated) {
          this.templateDataChanged();
        }
      },
      // 打开分支条件编辑
      onOpenConditionEdit(data) {
        this.isShowConditionEdit = true;
        this.conditionData = { ...data };
        const { nodeId } = data;
        let gateways = {};
        let loopNodeId = '';
        if (this.gateways[nodeId]) {
          gateways = this.gateways;
        } else {
          const activitiesList = Object.values(this.activities);
          for (const act of activitiesList) {
            if (act.type !== 'SubCanvas' || !act.pipeline || !act.pipeline.gateways) continue;
            if (act.pipeline.gateways[nodeId]) {
              gateways = act.pipeline.gateways;
              loopNodeId = act.id;
              break;
            }
          }
        }
        this.conditionEditGateways = gateways;
        this.conditionEditLoopNodeId = loopNodeId;
      },
      // 分支条件侧滑点击遮罩事件
      onBeforeClose() {
        this.$bkInfo({
          ...this.infoBasicConfig,
          confirmFn: () => {
            this.isShowConditionEdit = false;
          },
        });
      },
      onCloseConfigPanel(openVariablePanel) {
        this.isShowConditionEdit = false;
        this.backToVariablePanel = false;
        if (openVariablePanel) {
          this.onChangeSettingPanel('globalVariableTab');
        }
      },
      // 更新分支数据
      updateCanvasCondition(data) {
        // 更新 canvas 页面数据
        this.$refs.processCanvas.updateConditionCanvasData(data);
      },
      // 流程模板数据编辑更新
      modifyTemplateData(data) {
        this.templateDataLoading = true;
        this.setPipelineTree(data);
        this.$nextTick(() => {
          this.templateDataLoading = false;
        });
      },
      handlerGuideTips() {
        if (this.type === 'new') {
          const config = this.nodeGuideConfig;
          this.nodeGuide = new Guide(config);
          this.nodeGuide.mount(document.querySelector('.task-node'));
          this.nodeGuide.instance.show(1000);
        }
      },
      hideGuideTips() {
        if (this.nodeGuide) {
          this.nodeGuide.instance.hide();
        }
      },
      canvasMounted() {
        this.handlerGuideTips();
      },
      // 查看需要更新的子流程
      viewUpdatedNode(id) {
        this.moveNodeToView(id);
      },
      // 全局变量引用详情点击回调
      onCitedNodeClick(data) {
        const { group, id } = data;
        this.backToVariablePanel = true;
        if (group === 'activities') {
          this.activeSettingTab = '';
          this.showConfigPanel(id);
        } else if (group === 'conditions') {
          const nodeId = this.lines.find(line => line.id === id).source.id;
          const lineCondition = this.gateways[nodeId].conditions[id];
          const { evaluate, name } = lineCondition;
          const conditionData = {
            id,
            name,
            nodeId,
            overlayId: `condition${id}`,
            value: evaluate,
          };
          this.activeSettingTab = '';
          this.onOpenConditionEdit(conditionData);
        }
      },
      // 显示循环流全局变量面板
      onShowLoopVariables(loopNodeId) {
        const loopNode = this.$store.state.template.activities[loopNodeId];
        if (!loopNode || loopNode.type !== 'SubCanvas') {
          return;
        }
        this.isLoopVariablePanelShow = true;
        this.loopNodeIdForVariables = loopNodeId;
        // 关闭其他面板
        this.isNodeConfigPanelShow = false;
        this.isShowConditionEdit = false;
      },
      // 循环流容器节点 resize 结束：持久化尺寸到 location 数据
      onLoopGroupResizeEnd(node) {
        const { id } = node;
        const { x, y } = node.position();
        const { width, height } = node.size();
        this.setLocationXY({ id, x, y, width, height });
        this.$emit('templateDataChanged');
      },
      // 循环流变量面板引用节点点击回调
      onLoopVariableCitedNodeClick(data) {
        const { group, id } = data;
        // 关闭循环流变量面板
        this.isLoopVariablePanelShow = false;
        if (group === 'activities') {
          // 打开节点配置面板
          this.showConfigPanel(id);
        } else if (group === 'conditions') {
          const loopNode = this.$store.state.template.activities[this.loopNodeIdForVariables];
          const { gateways, line } = loopNode.pipeline;
          const curLLine = line.find(l => l.id === id);
          const nodeId = curLLine.source.id;
          const lineCondition = gateways[nodeId]?.conditions?.[id];
          const { evaluate, name } = lineCondition;
          const conditionData = {
            id,
            name,
            nodeId,
            overlayId: `condition${id}`,
            value: evaluate,
          };
          this.onOpenConditionEdit(conditionData);
        }
      },
      // 更新循环流内部变量
      onUpdateLoopVariable(payload) {
        this.editLoopInnerVariable(payload);
        this.templateDataChanged();
      },
      // 添加循环流内部变量
      onAddLoopVariable(payload) {
        const { loopNodeId, variable } = payload;
        // 生成变量 key
        const loopNode = this.$store.state.template.activities[loopNodeId];
        const constants = loopNode && loopNode.pipeline ? loopNode.pipeline.constants : {};
        const varLen = Object.keys(constants).length;
        variable.key = `\${${variable.name}_${varLen}}`;
        variable.index = varLen;
        this.addLoopInnerVariable({ loopNodeId, variable });
        this.templateDataChanged();
      },
      // 删除循环流内部变量
      onDeleteLoopVariable(payload) {
        this.deleteLoopInnerVariable(payload);
        this.templateDataChanged();
      },
      // 改变循环流内部变量输出状态
      onChangeLoopVariableOutput({ key, checked, loopNodeId }) {
        this.setLoopInnerVariableOutput({ loopNodeId, key, checked });
        this.templateDataChanged();
      },
      /**
       * 移动画布，将节点放到画布左上角
       */
      moveNodeToView(id) {
        if (this.templateComponentName === 'StageCanvas') {
          // 若为stageCanvas则直接打开编辑窗
          this.onShowNodeConfig(id);
        } else {
          this.$refs.processCanvas.setCanvasPosition(id);
          // 移动画布到选中节点位置的摇晃效果
          const nodeEl = document.querySelector(`g[data-cell-id="${id}"] .custom-node`);
          if (nodeEl) {
            nodeEl.classList.add('node-shake');
            setTimeout(() => {
              nodeEl.classList.remove('node-shake');
            }, 500);
          }
        }
      },
      // 开启子流程更新的小红点动画效果
      showDotAnimation(id) {
        this.clearDotAnimation();
        let data = id;
        if (!Array.isArray(id)) {
          data = [id];
        }
        data.forEach((item) => {
          const nodeDot = document.querySelector(`#${item} .updated-dot`);
          if (nodeDot) {
            nodeDot.classList.add('show-animation');
          }
        });
      },
      // 关闭所有子流程更新的小红点动画效果
      clearDotAnimation() {
        const updateNodesDot = document.querySelectorAll('.subprocess-node .updated-dot');
        updateNodesDot.forEach((item) => {
          item.classList.remove('show-animation');
        });
      },
      // 本地快照面板新增快照
      onCreateSnapshoot(type) {
        this.snapshootTimer && clearTimeout(this.snapshootTimer);
        this.setTplSnapshoot();
        if (!type) {
          this.$bkMessage({
            message: i18n.t('新增流程本地快照成功'),
            theme: 'success',
          });
        }
        this.snapshoots = this.getTplSnapshoots();
        this.openSnapshootTimer();
      },
      // 使用快照还原流程模板
      onUseSnapshoot(args) {
        const [template, index] = args;
        const name = i18n.t('最近快照已保存，并恢复至原序号为') + index + i18n.t('的快照');
        this.setTplSnapshoot(name);
        this.replaceTemplate(template);
        this.templateDataLoading = true;
        // this.hideConfigPanel()
        this.$nextTick(() => {
          this.templateDataLoading = false;
          this.snapshoots = this.getTplSnapshoots();
          this.$bkMessage({
            message: i18n.t('替换流程成功'),
            theme: 'success',
          });
          // 更新画布节点状态，需要画布数据更新到 DOM 后再执行
          this.$nextTick(() => {
            this.updateAllNodeInfo();
          });
        });
      },
      // 更新快照名称
      onUpdateSnapshoot(data) {
        const id = this.spaceId;
        const tpl = this.type === 'edit' ? this.templateId : this.tplUUID;
        tplSnapshoot.update(this.username, id, tpl, data);
        this.snapshoots = this.getTplSnapshoots();
      },
      // 设置快照定时器
      openSnapshootTimer() {
        this.snapshootTimer && clearTimeout(this.snapshootTimer);
        this.snapshootTimer = setTimeout(() => {
          this.setTplSnapshoot();
          this.snapshoots = this.getTplSnapshoots();
          this.openSnapshootTimer();
        }, 5 * 60 * 1000);
      },
      // 添加快照
      setTplSnapshoot(name = i18n.t('自动保存')) {
        const id = this.spaceId;
        const tpl = this.type === 'edit' ? this.templateId : this.tplUUID;
        const data = {
          name,
          timestamp: new Date().getTime(),
          template: this.getLocalTemplateData(),
        };
        tplSnapshoot.create(this.username, id, tpl, data);
      },
      // 获取快照列表
      getTplSnapshoots() {
        const id = this.spaceId;
        const tpl = this.type === 'edit' ? this.templateId : this.tplUUID;
        return tplSnapshoot.getTplSnapshoots(this.username, id, tpl).slice()
          .reverse();
      },
      // 清除临时快照
      clearTempSnapshoot() {
        const id = this.spaceId;
        tplSnapshoot.deleteTplSnapshoots(this.username, id, this.tplUUID);
      },
      // 保存临时快照为改流程模板快照
      saveTempSnapshoot(templateId) {
        const id = this.spaceId;
        tplSnapshoot.replaceSnapshootTplKey(this.username, id, this.tplUUID, templateId);
      },
      handleBeforeUnload(e) {
        e.returnValue = i18n.t('系统不会保存您所做的更改，确认离开？');
        return i18n.t('系统不会保存您所做的更改，确认离开？');
      },
      handleUnload() {
        if (this.type === 'edit') {
          const data = this.getTplTabData();
          tplTabCount.setTab(data, 'del');
        }
      },
      // 多 tab 打开同一流程模板
      async onMultipleTabConfirm() {
        try {
          await this.checkNodeAndSaveTemplate();
          this.multipleTabDialogShow = false;
        } catch (error) {
          console.warn(error);
        }
      },
      getTplTabData() {
        return {
          user: this.username,
          id: this.common ? 'common' : this.projectId,
          tpl: this.templateId,
        };
      },
      togglePreviewMode(isPreview) {
        this.isPreviewMode = isPreview;
      },
      setExcludeNode(val) {
        this.excludeNode = val;
      },
      // 编辑执行方案弹框 确定事件
      async onConfirmSave() {
        if (this.isEditProcessPage) {
          await this.saveTemplate();
          this.isExecuteSchemeDialog = false;
          this.isEditProcessPage = false;
          this.isTemplateDataChanged = false;
        }
      },
      // 编辑执行方案弹框 取消事件
      onCancelSave() {
        this.isExecuteSchemeDialog = false;
        this.isExecuteScheme = false;
      },
      // 获取空间相关配置
      async getSpaceRelatedConfig() {
        try {
          const resp = await this.loadSpaceRelatedConfig({ id: this.templateId });
          if (resp.result) {
            this.spaceRelatedConfig = resp.data;
          }
        } catch (error) {
          console.warn(error);
        }
      },
      // 查看全部版本
      onViewAllVerison() {
        this.isSubflowNodeConfig = false;
        this.isShowVersionList = true;
      },
      async onSelectVersionChange(version, isDraftVersion, isLaterVersion, needToProhibitEdit) {
        if (this.isManualVersionChange && isDraftVersion && !this.isAtPublish) {
          this.isManualVersionChange = false;
          try {
            await this.getDraftPipelineTree();
          } catch (e) {
            console.error(e);
          } finally {
            this.isManualVersionChange = true;
          }
        } else if (version) {
          const previewData = await this.gerTemplatePreviewData({
            templateId: this.templateId,
            version,
          });
          const pipelineTree = previewData.data.pipeline_tree;
          this.setPipelineTree(pipelineTree);
          this.isChangeTplVersionTime = new Date().getTime();
          this.compVersion = version;
          // 开启版本管理且非最新已发布版本时，需要用该版本数据构造 subprocess_info
          if (this.isEnableVersionManage && version !== this.latestedVersion) {
            this.buildSubprocessInfoFromTree(pipelineTree);
          } else {
            // 最新已发布版本或未开启版本管理，同步 store 的 subprocess_info 到画布节点
            this.syncCanvasSubflowHasUpdated();
          }
        }
        this.isAtPublish = false;
        // this.isNeedToProhibitEdit = !isDraftVersion && isLaterVersion;
        this.isNeedToProhibitEdit = needToProhibitEdit;
      },
      async onRollbackVersion() {
        await this.getDraftPipelineTree();
        this.onRefreshVersionList();
      },
      async onEditVersionListItem(value, isHaveDraftVersion) {
        await this.getDraftPipelineTree(isHaveDraftVersion);
      },
      async onPublishTemplate() {
        try {
          this.isAtPublish = true;
          await this.getTemplateData();
          await this.onRefreshVersionList();
        } catch (e) {
          console.error(e);
        } finally {
          this.isAtPublish = false;
        }
      },
      async onEditTemplate() {
        if (this.isEnableVersionManage) {
          await this.getDraftPipelineTree(true);
        }
      },
      async onEditFlowTemplate() {
        const { params, query, name } = this.$route;
        this.$router.push({
          name,
          params: { ...params, type: 'edit' },
          query: Object.assign({}, query),
        });
      },
      goBackViewMode() {
        this.isBackViewMode = true;
        this.$bkInfo({
          ...this.infoBasicConfig,
          confirmFn: () => {
            // 返回查看模式时初始化数据
            this.isTemplateDataChanged = false;
            this.isGlobalVariableUpdate = false;
            this.$router.back();
            this.initData();
          },
        });
      },
      onSaveFlowTemplate(flowData) {
        // 未开启版本管理，保存后回到查看模式
        if (this.isEnableVersionManage) {
          this.getDraftPipelineTree();
          return;
        }
        // 从编辑模式保存，跳转到查看模式
        this.$router.replace({
          name: 'templatePanel',
          params: { type: 'view' },
          query: Object.assign({ templateId: flowData.id }, this.$route.query),
        });
      },
      // SDK 执行流程成功回调
      onFlowExecuteSuccess({ createResult, executeResult }) {
        // 使用 result.executeResult.data.url 跳转任务详情
        const executeUrl = executeResult?.data?.url;
        if (executeUrl) {
          window.open(executeUrl, '_blank');
          return;
        }
        const taskId = createResult?.data?.id;
        if (!taskId) {
          return;
        }
        const { href } = this.$router.resolve({
          name: 'taskExecute',
          params: { spaceId: this.spaceId },
          query: { instanceId: taskId },
        });
        window.open(href, '_blank');
      },
      onViewSubflow(template) {
        const { name } = this.$route;
        const pathData = {
          name,
          params: {
            type: 'view',
            templateId: template.id,
          },
        };
        const { href } = this.$router.resolve(pathData);
        window.open(href, '_blank');
      },
      handleFlowBack() {
        // isEditProcessPage是为了区别执行方案页面(bkflow无执行方案)
        const edited = this.$refs.flowEditRef?.isFlowEdited;
        if (this.type === 'edit' && edited) {
          // 编辑态下返回上一个路由时先保存再back
          this.$bkInfo({
            ...this.infoBasicConfig,
            confirmFn: () => {
              // 返回查看模式时初始化数据
              this.$router.back();
              this.initData();
            },
          });
        } else {
          this.$router.push({
            name: 'spaceAdmin',
            query: {
              space_id: this.spaceId,
              activeTab: 'template',
            },
          });
        }
      },
      handleLabelManage() {
        console.log('handleLabelManage', this.spaceId);
        const { href } = this.$router.resolve({
          name: 'spaceAdmin',
          query: {
            space_id: this.spaceId,
            activeTab: 'labelManage',
          },
        });
        window.open(href, '_blank');
      },
      // 新版画布 - 离开前确认
      handleBeforeLeave(isEdited) {
        console.log('离开前确认-isEdited', isEdited);
        if (!isEdited) return Promise.resolve(true);
        // return new Promise((resolve) => {
        //   this.$bkInfo({
        //     title: this.$t('确认离开？'),
        //     subtitle: this.$t('当前流程未保存，离开将丢失修改'),
        //     confirmFn: () => resolve(true),
        //     cancelFn: () => resolve(false),
        //   });
        // });
      },
      // 关闭版本列表侧滑
      onCloseVersionListPanel() {
        this.isShowVersionList = false;
      },
      onRefreshVersionList(draftInfo) {
        this.$refs.templateHeader.getVersionList(draftInfo);
      },
      viewAllSubflowVerison(basicInfo) {
        this.subTemplateId = basicInfo.tpl;
        this.isSubflowNodeConfig = true;
        this.isShowVersionList = true;
      },
      // 关闭子流程版本侧滑
      closeSubflowVersionPanel() {
        this.isShowVersionList = false;
      },
    },
    beforeRouteLeave(to, from, next) { // leave or reload page
      if (this.allowLeave || !this.isTemplateDataChanged) {
        this.clearAtomForm();
        // 清除快照定时器
        this.snapshootTimer && clearTimeout(this.snapshootTimer);
        // 流程模板为克隆和新建状态且为保存时，退出需要清除快照
        this.type !== 'edit' && this.clearTempSnapshoot();
        next();
      } else {
        this.leaveToPath = to.fullPath;
        this.$bkInfo({
          ...this.infoBasicConfig,
          cancelFn: () => {
            bus.$emit('cancelRoute');
            this.setSpaceId(this.tplSpaceId);
          },
          confirmFn: () => {
            this.allowLeave = true;
            this.$router.push({ path: this.leaveToPath });
          },
        });
      }
    },
  };
</script>
<style lang="scss" scoped>
    .template-page {
        position: relative;
        height: 100%;
        overflow: hidden;
    }
    .tpl-view-model {
        ::v-deep .jsflow .tool-panel-wrap {
            left: 40px;
        }
        ::v-deep .small-map {
            left: 40px;
        }
    }
    .update-tips {
        position: absolute;
        top: 64px;
        left: 520px;
        min-height: 40px;
        overflow: hidden;
        z-index: 4;
        transition: left 0.5s ease;
    }
    .pipeline-canvas-wrapper {
        height: 100%;
    }
    .template-canvas {
        position: relative;
        height: calc(100vh - 48px);
    }
    .side-content {
        position: absolute;
        top: 59px;
        right: 0px;
        height: calc(100% - 58px);
    }
    .leave-tips {
        padding: 30px;
    }
    ::v-deep .multiple-tab-dialog-content {
        padding: 40px 0;
        text-align: center;
        h3 {
            margin: 0;
            font-size: 24px;
            font-weight: normal;
        }
        p {
            margin: 6px 0 20px;
            font-size: 14px;
            color: #ff9c01;
        }
        .action-wrapper .bk-button {
            margin-right: 6px;
        }
    }
</style>
<style lang="scss">
    .template-edit-dialog {
        .bk-dialog-body {
            padding: 0;
        }
        .template-edit-dialog-content {
            padding: 20px 0 40px 0;
            text-align: center;
            .save-tpl-tips {
                font-size: 24px;
                margin-bottom: 20px;
                padding: 0 10px;
            }
            .multiple-tab-dialog-tip {
                margin-bottom: 10px;
                font-size: 14px;
                color: #ff9c01;
            }
            .action-wrapper .bk-button {
                margin: 10px 6px 0 0;
            }
        }
    }
    .var-dirty-data-dialog {
        .bk-dialog-sub-header {
            font-size: 14px;
            line-height: 1.5;
            padding: 5px 25px 15px;
            color: #63656e;
        }
        .bk-info-box .bk-dialog-footer {
            text-align: right;
            padding: 0 25px 15px;
        }
    }

</style>
