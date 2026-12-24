### 租户访问约束

开启多租户时，全租户应用必须通过 `X-Bk-Tenant-Id` 指定本次请求租户；单租户应用可省略该头，使用 JWT 中已认证的应用租户，显式传入时必须一致。本次请求租户必须与资源所属空间租户一致；同一个全租户应用应在各租户分别创建空间。原有应用与空间/模板绑定仍需满足。若 JWT 包含已认证用户，其租户也必须一致。缺少或不匹配时拒绝请求。

应用态接口不要求额外用户身份。SDK 用户态接口仍要求已认证用户，平台管理员和空间管理员同样不能跨租户。关闭多租户模式时保持单租户行为。

### 资源描述

创建流程（SDK接口）

### 输入通用参数说明

| 参数名称          | 参数类型   | 必须 | 参数说明                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | 是  | 应用ID(app id)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取     |
| bk_app_secret | string | 是  | 安全秘钥(app secret)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取 |

### 权限说明

该接口需要用户是系统超级管理员或指定空间的超级管理员，**不需要 BKFLOW-TOKEN**。

### 路径参数

| 字段      | 类型     | 必选 | 描述   |
|---------|--------|----|------|
| space_id | string | 是  | 空间ID |

### 接口参数

| 字段            | 类型     | 必选 | 描述               |
|---------------|--------|----|------------------|
| name          | string | 是  | 模板名称             |
| desc          | string | 否  | 模板描述             |
| notify_config | json   | 否  | 通知配置             |
| scope_type    | string | 否  | 模板范围类型           |
| scope_value   | string | 否  | 模板范围值            |
| source        | string | 否  | 模板来源(空间接入方自定义字段) |
| extra_info    | dict   | 否  | 模板额外信息           |
| label_ids     | list   | 否  | 标签ID列表 |

### 请求参数示例

```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "bk_username or bk_token": "xxxx",
    "name": "新流程",
    "desc": "流程描述",
    "label_ids": [1, 2, 3]
}
```

### 返回结果示例

```json
{
    "result": true,
    "data": {
        "id": 4,
        "space_id": 2,
        "name": "新流程",
        "desc": "流程描述",
        "notify_config": {},
        "scope_type": null,
        "scope_value": null,
        "pipeline_tree": {},
        "source": null,
        "version": "",
        "is_enabled": true,
        "extra_info": {}
    },
    "message": "",
    "code": "0"
}
```

### 返回结果参数说明

| 字段      | 类型     | 描述                    |
|---------|--------|-----------------------|
| result  | bool   | 返回结果，true为成功，false为失败 |
| code    | string | 返回码，0表示成功，其他值表示失败     |
| message | string | 错误信息                  |
| data    | dict   | 返回数据                  |

#### data 字段说明

参考 `sdk_fetch_template.md` 中的 data 字段说明。

### 流程保存拦截（新增已停用插件）

新建流程时若使用了已停用的插件，本接口返回 `result=false`（HTTP 200），`data` 中带完整拦截清单：

```json
{
    "result": false,
    "data": {
        "detail": ["流程中新增了已停用的插件，请移除或替换后再保存"],
        "blocked_nodes": [
            {
                "plugin_type": "builtin",
                "source_key": "builtin",
                "plugin_code": "bk_wecom_robot",
                "plugin_name": "企业微信发机器人",
                "node_id": "n_123",
                "node_name": "边特来发告警",
                "reason": "已统一迁移到「发送通知」插件，插件、组件机器人即将停用",
                "replace_plugin": {
                    "plugin_type": "builtin", "source_key": "builtin",
                    "plugin_code": "bk_notify", "plugin_name": "发送通知"
                }
            }
        ]
    },
    "code": 500,
    "message": "[ErrorDetail(string='流程中新增了已停用的插件，请移除或替换后再保存', code='invalid')]"
}
```

| 字段 | 说明 |
|---------|------|
| `data.detail` | 提示文案数组 |
| `data.blocked_nodes[].plugin_name` | 插件展示名 |
| `data.blocked_nodes[].node_id` / `node_name` | 用了该插件的节点，`node_id` 用于画布高亮 |
| `data.blocked_nodes[].reason` | 停用原因，管理员未填时为空串 |
| `data.blocked_nodes[].replace_plugin` | 建议替换插件（含 `plugin_name` 展示名），无建议为 null |
| `plugin_type` / `source_key` / `plugin_code` | 插件身份三元组；`source_key` 为对外「来源 id」口径（builtin/bk_plugin 返回自身类型名，api 返回来源 key） |

新建流程没有基线，流程树中出现的已停用插件节点一律拦截。仅对已完成插件目录迁移的空间生效。

> 保存已有流程接口（`sdk_update_template`）同样具备此拦截行为，其响应结构为 `data.pipeline_tree.detail` 与 `data.pipeline_tree.blocked_nodes`（比本接口多一层 `pipeline_tree`）。


