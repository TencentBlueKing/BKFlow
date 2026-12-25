<template>
  <div class="task-list">
    <table-operate
      ref="tableOperate"
      :space-id="spaceId"
      :placeholder="
        $t(
          'ID/任务名称/标签/创建人/执行人/所属模板 ID/所属作用域类型/所属作用域值'
        )
      "
      :search-list="searchList"
      @updateSearchValue="searchValue = $event"
      @changeRequest="handleSearchSelectChange">
      <bk-button
        v-if="isAdmin"
        theme="primary"
        :disabled="!spaceId"
        @click="onEngineOperate">
        {{ $t("引擎操作") }}
      </bk-button>
    </table-operate>
    <bk-table
      v-bkloading="{ isLoading: listLoading }"
      :data="taskList"
      :pagination="pagination"
      :size="setting.size"
      :max-height="tableMaxHeight"
      @page-change="handlePageChange"
      @page-limit-change="handlePageLimitChange">
      <bk-table-column
        v-for="item in setting.selectedFields"
        :key="item.id"
        :label="item.label"
        :prop="item.id"
        :render-header="renderTableHeader"
        :width="item.width"
        :show-overflow-tooltip="item.id !== 'label'"
        :class-name="item.id === 'label' ? 'label-column' : ''"
        :min-width="item.min_width">
        <template slot-scope="props">
          <div v-if="item.id === 'id'">
            <span
              v-if="props.row.isHasChild || (props.row.children && props.row.children.length !== 0)"
              :style="{ 'margin-left': `${(props.row.level) * 20}px` }">
              <i
                :class="['commonicon-icon', 'common-icon-next-triangle-shape', props.row.isOpen ? 'show-chd' : 'close-chd']"
                @click="getCurProcessChdProcess(props.row)" />
            </span>
            <span
              v-else
              :style="{ 'margin-left': `${(props.row.level) * 20}px`, width: '12px', display: 'inline-block' }" />
            <span>{{ props.row[item.id] || '--' }}</span>
          </div>
          <div v-else-if="item.id === 'name'">
            <router-link
              class="task-name"
              :to="getTaskExecuteRouteSync(props.row.id, spaceId, {
                type:
                  createMethod === 'MOCK'
                    ? 'mock'
                    : undefined,
              })">
              {{ props.row.name }}
            </router-link>
          </div>
          <div
            v-else-if="item.id === 'label'"
            class="label-cell">
            <label-cascade
              :value="props.row.labels"
              scope="task"
              :need-update="needUpdate"
              @confirm="onConfirmEditLabel(props.row, $event)">
              <template #trigger="{ list, isShow }">
                <div
                  v-if="isShow"
                  class="edit-label-cell">
                  <div class="label-list">
                    <span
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
                        @mousedown.native.stop.prevent="
                          onDeleteLabel(
                            props.row,
                            label
                          )
                        " />
                    </span>
                  </div>
                </div>
                <LabelCell
                  v-else
                  :tags="list" />
              </template>
            </label-cascade>
          </div>
          <div
            v-else-if="item.id === 'state'"
            class="task-status">
            <span :class="props.row.cls" />
            <span class="task-status-text">{{
              props.row.state_text || "--"
            }}</span>
          </div>
          <div v-else-if="item.id === 'trigger_method'">
            <span>{{
              $t(triggerMethodName[props.row.trigger_method])
            }}</span>
          </div>
          <template v-else-if="['creator', 'executor'].includes(item.id)">
            <UserDisplayName :name="props.row[item.id]" />
          </template>
          <!-- 其他 -->
          <template v-else>
            <span>{{ props.row[item.id] || "--" }}</span>
          </template>
        </template>
      </bk-table-column>
      <bk-table-column
        :label="$t('操作')"
        fixed="right"
        width="150">
        <template slot-scope="props">
          <bk-button
            theme="primary"
            text
            @click="onDeleteTask(props.row)">
            {{ $t("删除") }}
          </bk-button>
        </template>
      </bk-table-column>
      <bk-table-column type="setting">
        <bk-table-setting-content
          :fields="setting.fieldList"
          :selected="setting.selectedFields"
          :size="setting.size"
          @setting-change="handleSettingChange" />
      </bk-table-column>
      <div
        slot="empty"
        class="empty-data">
        <NoData
          :type="isSearchEmpty ? 'search-empty' : 'empty'"
          :message="isSearchEmpty ? $t('搜索结果为空') : ''"
          @searchClear="updateSearchSelect" />
      </div>
    </bk-table>
  </div>
</template>

<script>
import { mapState, mapActions, mapMutations } from 'vuex';
import CancelRequest from '@/api/cancelRequest.js';
import NoData from '@/components/common/base/NoData.vue';
import moment from 'moment-timezone';
import tableHeader from '@/mixins/tableHeader.js';
import tableCommon from '../mixins/tableCommon.js';
import TableOperate from '../common/TableOperate.vue';
import i18n from '@/config/i18n/index.js';
import LabelCascade from '../common/LabelCascade.vue';
import LabelCell from '../Template/label-cell.vue';
import tools from '@/utils/tools.js';
import UserDisplayName from '@/components/common/Individualization/UserDisplayName.vue';
import { getTaskExecuteRouteSync } from '@/utils/canvasRoute.js';

const TABLE_FIELDS = [
    {
        id: 'id',
        label: 'ID',
        disabled: true,
        width: 100,
    },
    {
        id: 'scope_type',
        label: i18n.t('所属作用域类型'),
        width: 160,
    },
    {
        id: 'scope_value',
        label: i18n.t('所属作用域值'),
        width: 160,
    },
    {
        id: 'name',
        label: i18n.t('任务名称'),
        disabled: true,
        min_width: 200,
    },
    {
        id: 'label',
        label: i18n.t('标签'),
        width: 272,
    },
    {
        id: 'template_id',
        label: i18n.t('所属模板 ID'),
        width: 100,
    },
    {
        id: 'create_time',
        label: i18n.t('创建时间'),
        width: 280,
    },
    {
        id: 'creator',
        label: i18n.t('创建人'),
        width: 160,
    },
    {
        id: 'executor',
        label: i18n.t('执行人'),
        width: 160,
    },
    {
        id: 'state',
        label: i18n.t('状态'),
        width: 160,
    },
    {
        id: 'trigger_method',
        label: i18n.t('触发类型'),
        width: 160,
    },
    {
        id: 'start_time',
        label: i18n.t('开始时间'),
        width: 280,
    },
    {
        id: 'finish_time',
        label: i18n.t('结束时间'),
        width: 280,
    },
    {
        id: 'instance_id',
        label: i18n.t('引擎实例 Id'),
        width: 280,
    },
];
const SEARCH_LIST = [
    {
        id: 'id',
        name: 'ID',
    },
    {
        id: 'name',
        name: i18n.t('任务名称'),
        isDefaultOption: true,
    },
    {
        id: 'label',
        name: i18n.t('标签'),
    },
    {
        id: 'creator',
        name: i18n.t('创建人'),
    },
    {
        id: 'executor',
        name: i18n.t('执行人'),
    },
    {
        id: 'template_id',
        name: i18n.t('所属模板 ID'),
    },
    {
        id: 'scope_type',
        name: i18n.t('所属作用域类型'),
    },
    {
        id: 'scope_value',
        name: i18n.t('所属作用域值'),
    },
];
const TRIGGER_METHOD = {
    api: i18n.t('api触发'),
    manual: i18n.t('手动触发'),
    timing: i18n.t('定时触发'),
    subprocess: i18n.t('子流程触发'),
    sub_canvas: i18n.t('子画布触发'),
};
export default {
    name: 'TaskList',
    components: {
        NoData,
        TableOperate,
        LabelCascade,
        LabelCell,
        UserDisplayName,
    },
    mixins: [tableHeader, tableCommon],
    data() {
        return {
            deleting: false,
            tableFields: TABLE_FIELDS,
            defaultSelected: [
                'id',
                'name',
                'label',
                'creator_time',
                'creator',
                'executor',
                'state',
                'start_time',
                'finish_time',
            ],
            setting: {
                fieldList: TABLE_FIELDS,
                selectedFields: [],
                size: 'small',
            },
            dateFields: ['create_time', 'start_time', 'finish_time'],
            searchList: SEARCH_LIST,
            pageType: 'taskList', // 页面类型，在mixins中分页表格头显示使用
            triggerMethodName: TRIGGER_METHOD,
            needUpdate: false,
        };
    },
    computed: {
        ...mapState({
            isAdmin: state => state.isAdmin,
            taskList: state => state.taskList.taskListData,
        }),
    },
    methods: {
        getTaskExecuteRouteSync,
        ...mapActions('taskList/', [
            'loadTaskList',
            'deleteTask',
            'updateTaskLabel',
            'getTaskHasSubTaskList',
            'getTaskHasSubTasks',
        ]),
        ...mapActions('task/', [
            'getTaskStatus']
        ),
        ...mapMutations('taskList/', [
            'setTaskListData',
        ]),
        async getTaskList() {
            try {
                if (!this.spaceId) return;
                this.listLoading = true;
                const data = this.getQueryData();
                const [resp] = await Promise.all([
                    this.loadTaskList(data),
                    this.$store.dispatch('loadCanvasMode', this.spaceId),
                ]);
                const list = await this.setFillTaskField(resp.data.results);
                // 设置level初始值
                list.forEach((item) => {
                    item.level = 0;
                });
                const result = await this.setListHaveChild(list);
                this.setTaskListData(result);
                this.pagination.count = resp.data.count;
                const totalPage = Math.ceil(this.pagination.count / this.pagination.limit);
                if (!totalPage) {
                    this.totalPage = 1;
                } else {
                    this.totalPage = totalPage;
                }
            } catch (error) {
                console.warn(error);
            } finally {
                this.listLoading = false;
            }
        },
        // 判断每条记录是否有子流程并且设置
        async setListHaveChild(list) {
            try {
                const ids = list.map(item => item.id);
                const checkStatus = await this.getTaskHasSubTasks({
                    project_id: this.project_id,
                    task_ids: ids.toString(),
                    space_id: this.spaceId,
                });
                const childrenMap = (checkStatus && checkStatus.data && checkStatus.data.has_children_taskflow) || {};
                list.forEach((item) => {
                    item.isHasChild = !!childrenMap[item.id];
                });
            } catch (error) {
                console.warn(error);
                list.forEach((item) => {
                    item.isHasChild = false;
                });
            }
            return list;
        },
        // 获取当前流程的子流程列表
        async getCurProcessChdProcess(row) {
            const curTaskList = tools.deepClone(this.$store.state.taskList.taskListData);
            const curParent = curTaskList.find(item => item.id === row.id);
            curParent.isOpen = !row.isOpen;
            curParent.maxLevel = '';
            // table field
            const curField = this.setting.fieldList.find(item => item.id);
            let result = [];
            if (curParent.isOpen) {
                // 处理task与relations
                const taskIds = []; // task id
                const taskIdList = [];
                if (curParent.children && curParent.children.length !== 0) {
                    curParent.children.forEach((item) => {
                        item.isOpen = false; // 子流程默认icon close
                        item.level = curParent.level + 1;
                        result.push(item);
                    });
                    curField.width = 20 * (curParent.level + 1) + 100;
                } else {
                    const res = await this.getTaskHasSubTaskList({ task_id: row.id, space_id: this.spaceId });
                    const { tasks = [], relations = {} } = (res && res.data) || {};
                    const parentToChildren = {};
                    for (const [childId, parentId] of Object.entries(relations)) {
                        if (!parentToChildren[parentId]) {
                            parentToChildren[parentId] = [];
                        }
                        parentToChildren[parentId].push(Number(childId));
                    }
                    for (const [parentId, children] of Object.entries(parentToChildren)) {
                        taskIds.push({
                            id: Number(parentId),
                            children_id: children,
                        });
                    }
                    const rootObj = {};
                    taskIds.forEach((item) => {
                        item.children_id.forEach((ite) => {
                            rootObj[ite] = item.id in rootObj ? `${rootObj[item.id]},${item.id}` : item.id;
                            taskIdList.push({
                                id: ite,
                                parent_id: item.id,
                                root_id: rootObj[ite],
                                children: [],
                            });
                        });
                    });
                    const arrToTree = (arr, parentId, level = 1) => {
                        const result = [];
                        curParent.maxLevel = level;
                        arr.forEach((item) => {
                            if (item.parent_id === parentId) {
                                const task = tasks.find(task => task.id === item.id);
                                if (!task) return;
                                task.root_id = item.root_id;
                                result.push({
                                    ...item,
                                    level,
                                    ...task,
                                    children: arrToTree(arr, item.id, level + 1),
                                });
                            }
                        });
                        return result;
                    };
                    result = arrToTree(taskIdList, Number(row.id));
                    curField.width = 20 * curParent.maxLevel + 100;
                }
                curTaskList.splice(curTaskList.findIndex(item => item.id === row.id) + 1, 0, ...result);
                const fillTaskList = await this.setFillTaskField(curTaskList);
                this.setTaskListData(fillTaskList);
            } else {
                // 关闭获取已展开列的最大level
                const MaxLevel = Math.max(...curTaskList.map((item) => {
                    if (item.isOpen) {
                        return item.maxLevel;
                    }
                        return 0;
                }));
                const filterArr = this.filterTaskList(curTaskList, curParent.id);
                const fillTaskList = await this.setFillTaskField(filterArr);
                this.setTaskListData(fillTaskList);
                curField.width = 20 * MaxLevel + 100;
            }
        },
        // 关闭展开icon过滤列表
        filterTaskList(list, id, ids = []) {
            list.map((item) => {
                if (item.parent_id === id) {
                    ids.push(item.id);
                    this.filterTaskList(list, item.id, ids);
                }
            });
            return list.filter(item => !ids.includes(item.id));
        },
        async setFillTaskField(list) {
            try {
                const ids = list.map(task => task.id);
                const params = {
                    space_id: this.spaceId,
                    task_ids: ids,
                };
                const resp = await this.getTaskStatus(params);
                list.forEach((task) => {
                    const status = {};
                    if (task.is_expired) {
                        status.cls = 'expired bk-icon icon-clock-shape';
                        status.state_text = this.$t('已过期');
                    } else if (task.is_finished) {
                        status.cls = 'finished bk-icon icon-check-circle-shape';
                        status.state_text = this.$t('完成');
                    } else if (task.is_revoked) {
                        status.cls = 'revoke common-icon-dark-stop';
                        status.state_text = this.$t('终止');
                    } else if (task.is_started) {
                        status.cls = 'loading common-icon-loading';
                        const { state } = resp.data[task.id];
                        switch (state) {
                            case 'RUNNING':
                            case 'BLOCKED':
                                status.cls =                                    'running common-icon-dark-circle-ellipsis';
                                status.state_text = this.$t('执行中');
                                break;
                            case 'READY':
                                status.cls =                                    'running common-icon-dark-circle-ellipsis';
                                status.state_text = this.$t('排队中');
                                break;
                            case 'SUSPENDED':
                                status.cls =                                    'execute common-icon-dark-circle-pause';
                                status.state_text = this.$t('已暂停');
                                break;
                            case 'NODE_SUSPENDED':
                                status.cls = 'execute';
                                status.state_text = this.$t('节点暂停');
                                break;
                            case 'FAILED':
                                status.cls =                                    'failed common-icon-dark-circle-close';
                                status.state_text = this.$t('失败');
                                break;
                            default:
                                status.state_text = this.$t('未知');
                        }
                    } else {
                        status.cls = 'created common-icon-waitting';
                        status.state_text = this.$t('未执行');
                    }
                    Object.assign(task, status);
                });
                return list;
            } catch (error) {
                console.warn(error);
            }
        },
        getQueryData() {
            const source = new CancelRequest();
            const { query } = this.$route;
            this.pagination.current = query.current
                ? Number(query.current)
                : this.pagination.current;
            const {
                name,
                id,
                label,
                creator,
                create_time: createTime,
                start_time: startTime,
                finish_time: finishTime,
                executor,
                scope_type,
                scope_value,
                template_id,
                limit = this.pagination.limit,
            } = this.requestData;
            const data = {
                space_id: this.spaceId,
                limit,
                offset: (this.pagination.current - 1) * limit,
                name__icontains: name,
                id,
                label,
                creator,
                executor,
                scope_type,
                scope_value,
                template_id,
                cancelToken: source.token,
                create_method: this.createMethod,
            };
            if (createTime && createTime[0] && createTime[1]) {
                data.create_time__gte = moment(createTime[0]).format('YYYY-MM-DD HH:mm:ss');
                data.create_time__lte = moment(createTime[1]).format('YYYY-MM-DD HH:mm:ss');
            }
            if (startTime && startTime[0] && startTime[1]) {
                data.start_time__gte = moment(startTime[0]).format('YYYY-MM-DD HH:mm:ss');
                data.start_time__lte = moment(startTime[1]).format('YYYY-MM-DD HH:mm:ss');
            }
            if (finishTime && finishTime[0] && finishTime[1]) {
                data.finish_time__gte = moment(finishTime[0]).format('YYYY-MM-DD HH:mm:ss');
                data.finish_time__lte = moment(finishTime[1]).format('YYYY-MM-DD HH:mm:ss');
            }
            return data;
        },
        onDeleteTask(template) {
            const h = this.$createElement;
            this.$bkInfo({
                subHeader: h('div', { class: 'custom-header' }, [
                    h(
                        'div',
                        {
                            class: 'custom-header-title',
                            directives: [
                                {
                                    name: 'bk-overflow-tips',
                                },
                            ],
                        },
                        [this.$t('确认删除任务"{0}"?', [template.name])]
                    ),
                ]),
                extCls: 'dialog-custom-header-title',
                maskClose: false,
                width: 450,
                confirmLoading: true,
                cancelText: this.$t('取消'),
                confirmFn: async () => {
                    await this.onDeleteConfirm(template.id);
                },
            });
        },
        async onDeleteConfirm(taskId) {
            if (this.deleting) return;
            this.deleting = true;
            try {
                const data = {
                    space_id: this.spaceId,
                    task_ids: [taskId],
                };
                const resp = await this.deleteTask(data);
                if (resp.result === false) return;
                // 最后一页最后一条删除后，往前翻一页
                if (
                    this.pagination.current > 1
                    && this.totalPage === this.pagination.current
                    && this.pagination.count
                        - (this.totalPage - 1) * this.pagination.limit
                        === 1
                ) {
                    this.pagination.current -= 1;
                }
                this.getTaskList();
                this.updateUrl({ current: 1 });
                this.$bkMessage({
                    message: this.$t('任务删除成功！'),
                    theme: 'success',
                });
            } catch (e) {
                console.log(e);
            } finally {
                this.deleting = false;
            }
        },
        onEngineOperate() {
            this.$router.push({
                name: 'EnginePanel',
                params: {
                    spaceId: this.spaceId,
                },
                query: { type: this.$route.query.activeTab },
            });
        },
        onDeleteLabel(row, label) {
            if (!row || !label) return;
            const filterLabel = row.labels.filter(item => item.id !== label.id);
            this.$set(row, 'labels', filterLabel);
            this.needUpdate = true;
        },
        async onConfirmEditLabel(task, labels) {
            const data = {
                space_id: this.spaceId,
                task_id: task.id,
                label_ids: labels.map(item => item.id),
            };
            await this.updateTaskLabel(data);
            this.getTaskList();
            this.needUpdate = false;
        },
    },
};
</script>

<style lang="scss" scoped>
@import "../../../../scss/task.scss";
.task-status {
    @include ui-task-status;
    .task-status-text {
        vertical-align: middle;
    }
}
::v-deep .bk-table-empty-text {
    width: 100%;
}
.cascade-trigger {
    height: 32px;
    width: 242px;
}
.edit-label-cell {
    width: 242px;
    border: 1px solid #3a84ff;
    padding: 6px 16px;
    max-height: 120px;
    min-height: 20px;
    overflow: auto;
    .label-list {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        height: 100%;
        overflow: auto;
        .label-item {
            height: 16px;
            line-height: 16px;
            font-size: 12px;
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
}
::v-deep .label-column {
    .cell {
        height: 100%;
        &:hover {
        background-color: #f0f1f5;
    }
    }
}
.label-cell {
    height: 100%;
}
.show-chd {
    transform: rotate(90deg);
    display: inline-block;
    transition: 0.5s;
    position: relative;
    top: -2px;
    cursor: pointer;
}
.close-chd {
    transform: rotate(0deg);
    display: inline-block;
    transition: 0.5s;
    position: relative;
    top: -1px;
    cursor: pointer;
}
</style>
