"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited,
a Tencent company. All rights reserved.
Licensed under the MIT License (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on
an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND,
either express or implied. See the License for the
specific language governing permissions and limitations under the License.

We undertake not to change the open source license (MIT license) applicable

to the current version of the project delivered to anyone in the future.
"""

import re
from enum import Enum

from django.utils.translation import gettext_lazy as _

MAX_LEN_OF_TASK_NAME = 128
MAX_LEN_OF_TEMPLATE_NAME = 128
TEMPLATE_NODE_NAME_MAX_LENGTH = 50
USER_NAME_MAX_LENGTH = 32
ALL_SPACE = "*"
WHITE_LIST = "white_list"
BK_PLUGIN_SYNC_NUM = 100
TEMPLATE_MD5SUM_LENGTH = 32

formatted_key_pattern = re.compile(r"^\${(.*?)}$")


class PipelineContextObjType(Enum):
    instance = "instance"
    template = "template"


class TaskStates(Enum):
    CREATED = "CREATED"
    STARTED = "STARTED"
    FINISHED = "FINISHED"
    FAILED = "FAILED"
    REVOKED = "REVOKED"
    EXPIRED = "EXPIRED"


class TaskOperationType(Enum):
    create = _("创建")
    delete = _("删除")
    update = _("修改")
    start = _("执行")
    pause = _("暂停")
    resume = _("继续")
    revoke = _("撤消")

    # 任务节点操作
    callback = _("回调")
    retry = _("重试")
    loop_retry = _("循环重试")
    skip = _("跳过")
    loop_skip = _("循环跳过")
    skip_exg = _("跳过失败网关")
    skip_cpg = _("跳过并行条件网关")
    pause_subproc = _("暂停节点")
    resume_subproc = _("继续节点")
    forced_fail = _("强制失败")

    task_action = _("任务操作")
    nodes_action = _("节点操作")


class TaskOperationSource(Enum):
    """记录来源"""

    app = _("app 页面")
    api = _("api 接口")


class TemplateOperationType(Enum):
    create = _("创建")
    delete = _("删除")
    update = _("修改")
    release = _("发布")
    rollback = _("回滚")


class TaskTriggerMethod(Enum):
    """任务触发方式"""

    api = _("api")
    manual = _("手动")
    timing = _("定时")
    subprocess = _("子流程")
    sub_canvas = _("子画布")


class TemplateOperationSource(Enum):
    """记录来源"""

    app = _("app 页面")
    api = _("api 接口")
    parent = _("父任务")


class RecordType(Enum):
    """记录类型"""

    task = _("任务实例")
    task_node = _("任务节点")
    template = _("模版实例")


class WebhookScopeType(Enum):
    """webhook作用域类型"""

    SPACE = "space"
    TEMPLATE = "template"


class WebhookEventType(Enum):
    """webhook事件类型"""

    TEMPLATE_UPDATE = "template_update"
    TEMPLATE_CREATE = "template_create"
    TEMPLATE_RELEASE = "template_release"
    TASK_FAILED = "task_failed"
    TASK_FINISHED = "task_finished"
    TASK_CREATE = "task_create"
    TASK_PAUSED = "task_paused"
    TASK_RESUMED = "task_resumed"
    TASK_REVOKED = "task_revoked"


OPERATE_EVENT_MAP = {
    "pause": WebhookEventType.TASK_PAUSED.value,
    "resume": WebhookEventType.TASK_RESUMED.value,
    "revoke": WebhookEventType.TASK_REVOKED.value,
}


class TriggerConstantsMode(Enum):
    """触发器参数视图类型"""

    FORM = "form"
    JSON = "json"


class VariableType(Enum):
    """变量类型"""

    SPACE = "space"
    SCOPE = "scope"


VARIABLE_TYPES = [VariableType.SPACE.value, VariableType.SCOPE.value]


class ValidateType(Enum):
    TEMPLATE = "template"
    TASK = "task"
    GENERAL = "general"


class ValidatorCode(Enum):
    """流程校验器编码，集中管理各校验器的 code 标识，按归属类型分类"""

    # 模板类校验器
    TEMPLATE_MAKO_KEYWORD = "mako_keyword_validator"
    TEMPLATE_MUTUAL_EXCLUSION = "mutual_exclusion_validator"
    TEMPLATE_LOOP_VARIABLE = "loop_variable_validator"

    # 任务类校验器
    TASK_CONTEXT_HYDRATE = "context_hydrate_validator"

    # 通用类校验器
    GENERAL_SCHEMA = "schema_validator"
    GENERAL_CONSTANTS_KEY_PATTERN = "constants_key_pattern_validator"
    GENERAL_CONSTANTS_SOURCE_INFO = "constants_source_info_validator"
    GENERAL_OUTPUTS_KEY_PATTERN = "outputs_key_pattern_validator"
    GENERAL_PIPELINE_TREE = "pipeline_tree_validator"
    GENERAL_CONSTANTS = "constants_validator"


class DraftOperation(Enum):
    DELETE_OLDEST = "delete_oldest"  # 超过上限则删除最旧的一条，保留最新并保存新草稿
    CLEAR_KEEP_LATEST = "clear_keep_latest"


class DraftDiffResult(Enum):
    FIRST_RELEASE = "first_release"
    NO_CHANGE = "no_change"
    CHANGED = "changed"
