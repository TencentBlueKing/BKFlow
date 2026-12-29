<template>
  <div
    v-bkloading="{ isLoading: pageLoading, zIndex: 100 }"
    class="task-execute-detail-page"
    @bkflow-decision-inspect="inspectDecision">
    <bk-sideslider
      :is-show.sync="isNodeInfoPanelShow"
      width="min(720px, 100vw)"
      :title="$t('节点详情')"
      :quick-close="true">
      <DecisionRecord
        v-if="isNodeInfoPanelShow"
        slot="content"
        :key="decisionNode"
        :gate="decision.pipeline.gateways[decisionNode]"
        :pipeline="decision.pipeline"
        :step="decisionStep"
        :node-config="{ node_id: decisionNode, instance_id: instanceId, root_node: true, subprocess_stack: [] }"
        :phase="decisionPhaseText(decisionInfo.phase)"
        :busy="decisionBusy"
        :can-retry="canOperate && taskState.state !== 'REVOKED'"
        @force="operateDecision(true)"
        @retry="operateDecision(false)" />
    </bk-sideslider>
    <FlowExecuteBridge
      v-if="!pageLoading"
      :task-id="String(instanceId)"
      :show-header="showHeader"
      :api-config="canvasEditorApiConfig"
      @action-success="$emit('action-success', $event)"
      @back="handleBack"
      @view-flow="onViewFlow" />
  </div>
</template>
<script>
  import { mapActions, mapMutations } from 'vuex';
  import { FlowExecuteBridge } from '@blueking/bkflow-canvas-editor-vue2/flow-execute';
  import '@blueking/bkflow-canvas-editor-vue2/style';
  import '../../../template/TemplateEdit/canvasDecision.scss';
  import DecisionRecord from '../DecisionRecord.vue';
  import decisionActions from '../decisionActions';
  import * as canvasEditorApi from '../../../template/TemplateEdit/flowEditApi';
  import { getCanvasRoute } from '@/utils/canvasRoute.js';

  export default {
    name: 'TaskExecuteDetail',
    components: {
      DecisionRecord,
      FlowExecuteBridge,
    },
    mixins: [decisionActions],
    props: {
      showHeader: {
        type: Boolean,
        default: true,
      },
      spaceId: {
        type: [Number, String],
        default: '',
      },
      instanceId: {
        type: [Number, String],
        default: '',
      },
    },
    data() {
      return {
        pageLoading: false,
        isNodeInfoPanelShow: false,
        decision: null,
        decisionBusy: false,
        taskState: {},
        canOperate: false,
      };
    },
    computed: {
      decisionNode() {
        return this.decision?.id;
      },
      decisionStep() {
        return this.taskState.children?.[this.decisionNode] || {};
      },
      decisionInfo() {
        return this.decisionStep.ai_decision || {};
      },
      canvasEditorApiConfig() {
        return {
          scopeData: {
            scope_type: 'space',
            scope_value: this.spaceId,
            space_id: this.spaceId,
          },
          ...canvasEditorApi,
          getFlowTaskDetail: async (params) => {
            const detail = await canvasEditorApi.getFlowTaskDetail(params);
            this.canOperate = !!detail.auth?.includes('OPERATE');
            return detail;
          },
          fetchTaskState: async (params) => {
            const state = await canvasEditorApi.fetchTaskState(params);
            this.taskState = state;
            return state;
          },
          executeFlowTask: params => canvasEditorApi.executeFlowTask({ task_id: params.task_id, action: 'start' }),
          pauseFlowTask: params => canvasEditorApi.executeFlowTask({ task_id: params.task_id, action: 'pause' }),
          resumeFlowTask: params => canvasEditorApi.executeFlowTask({ task_id: params.task_id, action: 'resume' }),
          // SDK 契约要求 [{ key, value }] 数组；宿主 render_current_constants 返回 { data: { key: value } } 字典，需转换
          fetchTaskGlobalVariables: async (params) => {
            const resp = await canvasEditorApi.fetchTaskGlobalVariables(params);
            const constants = resp?.data ?? {};
            return Object.keys(constants).map(key => ({ key, value: constants[key] }));
          },
          // 循环体按次查看：编排统一在 SDK，宿主只提供底层批量接口
          getBatchTaskPipeline: params => canvasEditorApi.getBatchTaskPipeline({ ...params, space_id: Number(this.spaceId) }),
          getBatchTaskStates: params => canvasEditorApi.getBatchTaskStates({ ...params, space_id: Number(this.spaceId) }),
        };
      },
    },
    created() {
      if (!this.showHeader) return;
      this.setSpaceId(Number(this.spaceId));
      this.setPageTitle();
    },
    methods: {
      ...mapActions('task/', [
        'getTaskInstanceData',
        'instanceNodeOperate',
      ]),
      ...mapMutations([
        'setSpaceId',
      ]),
      inspectDecision({ detail }) {
        this.decision = detail;
        this.isNodeInfoPanelShow = true;
      },
      refreshDecision() {
        this.decision.refresh();
      },
      async setPageTitle() {
        try {
          const data = await this.getTaskInstanceData(this.instanceId);
          if (data?.name) {
            document.title = data.name;
          }
        } catch (e) {
          console.warn(e);
        }
      },
      async onViewFlow({ templateId }) {
        if (!templateId) return;
        const route = await getCanvasRoute(templateId, this.spaceId);
        const { href } = this.$router.resolve(route);
        window.open(href, '_blank');
      },
      handleBack() {
        if (window.history.length > 1) {
          this.$router.back();
        } else {
          this.$router.push({
            name: 'taskList',
            params: { spaceId: this.spaceId },
          });
        }
      },
    },
  };
</script>
<style lang="scss" scoped>
  .task-execute-detail-page {
    position: relative;
    height: 100%;
    overflow: hidden;
    background: #f4f7fa;
  }
</style>
