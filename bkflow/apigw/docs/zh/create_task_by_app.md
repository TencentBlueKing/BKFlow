### 租户访问约束

开启多租户时，全租户应用须用 `X-Bk-Tenant-Id` 选择请求租户。单租户应用默认使用已认证的应用租户，显式传入时须与其一致。已认证用户须属于请求租户。

访问 `single` 空间时，请求租户须与空间归属一致。访问 `global` 空间时，须使用绑定的全租户应用。空间归属 `system`，资源按请求租户和已有授权隔离，空间及模板绑定仍须匹配。

global 空间须同时验证用户身份、全租户应用及空间和流程的应用绑定。

应用、请求租户或所需的用户身份校验失败时返回 HTTP 403。创建失败时不发送创建成功事件。

### 资源描述

通过 bk_app_code 权限校验创建任务

此接口用于绑定了 bk_app_code 的流程创建任务，请求方的 bk_app_code 需要与流程模板绑定的 bk_app_code 一致才能创建任务。

**注意：此接口需要用户认证，创建者信息将从网关认证的用户信息中自动获取，无需传入 creator 参数。**

### 输入通用参数说明
| 参数名称          | 参数类型   | 必须 | 参数说明                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | 是  | 应用ID(app id)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取     |
| bk_app_secret | string | 是  | 安全秘钥(app secret)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取 |
| bk_username   | string | 是  | 用户名，用于用户认证                                                 |


#### 接口参数

| 字段                    | 类型     | 必选 | 描述                                    |
|----------------------|--------|----|---------------------------------------|
| name                  | string | 否  | 任务名                                   |
| description           | string | 否  | 描述                                    |
| constants             | json   | 否  | 任务启动参数                                |
| custom_span_attributes | dict   | 否  | 自定义 Span 属性，会添加到执行级根 Span 和所有节点上报的 Span 中，详见下方说明 |


路径参数:

| 字段      | 类型     | 必选 | 描述                                              |
|---------|--------|----|-------------------------------------------------|
| template_id | int | 是  | 模板 ID |


### 权限说明

- 模板必须绑定了 bk_app_code（创建模板时通过 bind_app_code 参数指定）
- 请求方的 bk_app_code 必须与模板绑定的 bk_app_code 一致
- 需要用户认证，创建者将使用网关认证的用户

### 开放插件治理说明

当模板中包含标准运维开放插件（`uniform_api v4.0.0`）时，创建任务前会校验插件目录状态、业务版本和空间启用状态。校验通过后，任务会保存开放插件引用快照与 schema 快照；校验失败时不会创建任务，并返回参数校验错误。

### custom_span_attributes 参数说明

`custom_span_attributes` 参数用于在创建任务时传递自定义属性到执行级根 Span 和所有节点上报的 Span 中，支持用户通过自定义属性来进行埋点上报。

**参数格式要求：**
- 类型：字典（dict）
- key：自定义属性名称（字符串）
- value：自定义属性值（字符串、数字等可序列化的值）

**使用场景：**
- 业务埋点：传入业务ID、订单ID等业务标识进行埋点上报
- 请求埋点：传入请求ID、调用链ID等请求标识进行埋点上报
- 环境埋点：传入环境类型、区域等环境信息进行埋点上报

**参数示例：**
```json
{
    "custom_span_attributes": {
        "business_id": "12345",
        "request_id": "req-abc-123",
        "user_type": "vip"
    }
}
```

**注意事项：**
- 自定义属性会被存储在任务的 `extra_info.custom_context.custom_span_attributes` 中
- 这些属性会添加到执行级根 Span 中，属性名格式为 `bkflow.<key>`
- 这些属性会通过 `TaskContext` 传递到所有节点的 Span 中
- 节点 Span 中自定义属性的优先级高于默认的 Span 属性（如 space_id、task_id 等），如果 key 相同会被覆盖
- 执行级根 Span 会保留 `task_id`、`space_id`、`pipeline_instance_id`、`operator` 等内置属性，不会被自定义属性覆盖

### 请求参数示例

```json
{
    "name": "任务名称",
    "constants": {
        "${param1}": "value1"
    }
}
```

带自定义 Span 属性的请求参数示例：
```json
{
    "name": "任务名称",
    "constants": {
        "${param1}": "value1"
    },
    "custom_span_attributes": {
        "business_id": "12345",
        "request_id": "req-abc-123"
    }
}
```

### 返回结果示例

```json
{
	"result": true,
	"data": {
		"id": 10,
		"space_id": 1,
		"scope_type": null,
		"scope_value": null,
		"instance_id": "6e15e7cf27ab3129878cdd9b95fff006",
		"template_id": 4,
		"name": "任务名称",
		"creator": "创建者",
		"create_time": "2023-04-23T21:10:06.826644+08:00",
		"executor": "",
		"start_time": null,
		"finish_time": null,
		"description": "",
		"is_started": false,
		"is_finished": false,
		"is_revoked": false,
		"is_deleted": false,
		"is_expired": false,
		"snapshot_id": 3,
		"execution_snapshot_id": 8,
		"tree_info_id": null,
		"extra_info": {}
	},
	"code": "0",
	"message": ""
}
```

### 错误返回示例

模板未绑定 bk_app_code:
```json
{
    "result": false,
    "message": "Template is not bindedto any bk_app_code. template_id=3"
}
```

bk_app_code 不匹配:
```json
{
    "result": false,
    "message": "The current application does not have permission to operate this template, app=other_app, template bindedapp=your_app"
}
```

### 返回结果参数说明

| 字段      | 类型     | 描述                    |
|---------|--------|-----------------------|
| result  | bool   | 返回结果，true为成功，false为失败 |
| code    | int / string | 返回码，0表示成功，其他值表示失败     |
| message | string | 错误信息                  |
| data    | dict   | 返回数据                  |

#### data[item]

| 字段                    | 类型     | 描述       |
|-----------------------|--------|----------|
| id                    | int    | 任务ID     |
| space_id              | int    | 空间ID     |
| scope_type            | string | 任务范围类型   |
| scope_value           | string | 任务范围值    |
| instance_id           | string | 实例ID     |
| template_id           | int    | 模板ID     |
| name                  | string | 任务名称     |
| creator               | string | 创建者      |
| create_time           | string | 创建时间     |
| executor              | string | 执行者      |
| start_time            | string | 开始时间     |
| finish_time           | string | 结束时间     |
| description           | string | 描述       |
| is_started            | bool   | 是否已开始    |
| is_finished           | bool   | 是否已结束    |
| is_revoked            | bool   | 是否已撤销    |
| is_deleted            | bool   | 是否已删除    |
| is_expired            | bool   | 是否已过期    |
| snapshot_id           | int    | 快照ID     |
| execution_snapshot_id | int    | 执行快照ID   |
| tree_info_id          | int    | 任务拓扑信息ID |
| extra_info            | dict   | 任务额外信息   |
