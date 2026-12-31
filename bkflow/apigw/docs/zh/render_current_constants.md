### 租户访问约束

开启多租户时，全租户应用须用 `X-Bk-Tenant-Id` 选择请求租户。单租户应用默认使用已认证的应用租户，显式传入时须与其一致。已认证用户须属于请求租户。

访问 `single` 空间时，请求租户须与空间归属一致。访问 `global` 空间时，须使用绑定的全租户应用。空间归属 `system`，资源按请求租户和已有授权隔离，空间及模板绑定仍须匹配。

### 资源描述

Query task global variables

### 输入通用参数说明
| 参数名称          | 参数类型   | 必须 | 参数说明                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | 是  | 应用ID(app id)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取     |
| bk_app_secret | string | 是  | 安全秘钥(app secret)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取 |

### 路径参数:

| 字段       | 类型    | 必选   | 描述   |
|----------|-------|------|------|
| space_id | int   | 是    | 空间ID |
| task_id  | int   | 是    | 任务ID |


### 返回结果示例

```json
{
    "result": true,
    "data": [
        {
            "key": "${_system}",
            "value": "<SystemObject: {'task_space_id': 1, 'task_scope_type': None, 'task_scope_value': None, 'operator': 'xxx', 'executor': 'xxx', 'task_id': 1, 'task_name': 'xx', 'is_mock': False, 'task_start_time': ''}>"
        }
    ],
    "message": "",
    "exc": null,
    "exc_trace": null,
    "trace_id": "00-3eea4f12ad7d8fa47dcec2101e1454c5-ce9f6da4d3c2b4d6-01"
}
```

### 返回结果参数说明

| 字段        | 类型    | 描述                                          |
|-----------|-------|---------------------------------------------|
| result    | bool  | 返回结果，true 为成功，false 为失败                     |
| message   | string| 错误信息，成功时为空串                                 |
| exc       | -     | 异常对象，成功时为 `null`                            |
| exc_trace | -     | 异常堆栈，成功时为 `null`                            |
| data      | array | 返回数据，任务当前已完成渲染的全局变量列表，每项结构见下表             |

#### data[item]

| 字段   | 类型    | 描述                                |
|------|-------|-----------------------------------|
| key  | string| 全局变量 KEY，例如 `${_system}` 表示系统内置变量 |
| value| -     | 变量当前渲染后的值                         |

