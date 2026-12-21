### 租户访问约束

开启多租户时，全租户应用必须通过 `X-Bk-Tenant-Id` 指定本次请求租户；单租户应用可省略该头，使用 JWT 中已认证的应用租户，显式传入时必须一致。本次请求租户必须与资源所属空间租户一致；同一个全租户应用应在各租户分别创建空间。原有应用与空间/模板绑定仍需满足。若 JWT 包含已认证用户，其租户也必须一致。缺少或不匹配时拒绝请求。

应用态接口不要求额外用户身份。SDK 用户态接口仍要求已认证用户，平台管理员和空间管理员同样不能跨租户。关闭多租户模式时保持单租户行为。

### 查询单个插件参数 Schema

#### 接口说明

查询指定插件的完整参数 schema（inputs 和 outputs）。

查询 `uniform_api v4.0.0` 开放插件时，插件必须已在当前空间开启。存量 V2/V3 仍按原远端 `meta_url` 查询。

#### 请求方法

GET

#### 请求参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| code | string | 否 | 插件 code，与 `plugin_id` 至少传一个 |
| plugin_id | string | 否 | 开放插件 ID，传入后优先作为 `code` 使用，便于查询 `uniform_api v4.0.0` 开放插件 |
| version | string | 否 | 插件版本，不传取最新 |
| plugin_version | string | 否 | 开放插件业务版本，传入后优先作为 `version` 使用 |
| plugin_source | string | 否 | 开放插件来源类型，查询 V4 开放插件时可消歧 |
| source_key | string | 否 | 开放插件来源标识，同 `plugin_id` 存在多个来源时用于消歧 |
| plugin_type | string | 否 | 消歧用，可选值: component, remote_plugin, uniform_api |
| scope_type | string | 否 | scope 类型 |
| scope_id | string | 否 | scope ID |

#### 响应参数

| 参数 | 类型 | 说明 |
|------|------|------|
| result | bool | 请求是否成功 |
| code | int | 错误码，0 为成功 |
| data | object | 插件详细信息 |
| data.code | string | 插件 code |
| data.name | string | 插件名称 |
| data.plugin_type | string | 插件类型 |
| data.version | string | 插件版本 |
| data.description | string | 插件描述 |
| data.plugin_source | string | 开放插件来源类型，仅 `uniform_api v4.0.0` 返回，如 `builtin` / `third_party` |
| data.plugin_code | string | 来源侧插件编码，仅 `uniform_api v4.0.0` 返回 |
| data.wrapper_version | string | BKFlow 包装器版本，仅 `uniform_api v4.0.0` 返回 |
| data.inputs | array | 输入参数列表 |
| data.inputs[].key | string | 参数标识 |
| data.inputs[].name | string | 参数名称 |
| data.inputs[].type | string | 参数类型 |
| data.inputs[].required | bool | 是否必填 |
| data.inputs[].description | string | 参数描述 |
| data.outputs | array | 输出参数列表 |
| data.outputs[].description | string | 字段说明，兼容提供方的 `desc` |
| data.outputs[].schema | object | 原始字段定义，可包含子属性、数组元素及其说明 |
| data.output_schema | object | V4 提供方声明的完整输出结构。本地 `$ref` 按此文档解析，包括 `definitions` 和 `$defs`。 |

`uniform_api v4.0.0` 开放插件若不可用或未开启，将返回失败信息，不返回 schema。存量 V2/V3 不套用这套校验。

#### 请求示例

```bash
curl -X GET 'http://{host}/space/1/get_plugin_schema/?code=job_fast_execute_script&plugin_type=component'
```

开放插件示例：

```bash
curl -X GET 'http://{host}/space/1/get_plugin_schema/?plugin_id=open_plugin_001&plugin_version=1.2.0&plugin_type=uniform_api&source_key=source-b'
```

#### 响应示例

```json
{
    "result": true,
    "code": 0,
    "data": {
        "code": "job_fast_execute_script",
        "name": "快速执行脚本",
        "plugin_type": "component",
        "version": "v1.0.0",
        "description": "执行脚本",
        "inputs": [
            {
                "key": "script_content",
                "name": "脚本内容",
                "type": "string",
                "required": true,
                "description": ""
            }
        ],
        "outputs": [
            {
                "key": "_result",
                "name": "执行结果",
                "type": "bool",
                "description": ""
            }
        ]
    }
}
```

开放插件响应示例：

```json
{
    "result": true,
    "code": 0,
    "data": {
        "code": "open_plugin_001",
        "name": "JOB 执行作业",
        "plugin_type": "uniform_api",
        "version": "1.2.0",
        "plugin_source": "builtin",
        "plugin_code": "job_execute_task",
        "wrapper_version": "v4.0.0",
        "description": "执行标准运维作业",
        "inputs": [],
        "outputs": [
            {
                "key": "job_inst_id",
                "name": "JOB 任务 ID",
                "type": "int",
                "description": "作业平台实例 ID",
                "schema": {"type": "int", "description": "作业平台实例 ID"}
            }
        ],
        "output_schema": {
            "type": "object",
            "properties": {"job_inst_id": {"type": "int", "description": "作业平台实例 ID"}}
        }
    }
}
```
