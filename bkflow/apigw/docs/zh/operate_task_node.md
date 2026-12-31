### 租户访问约束

开启多租户时，全租户应用须用 `X-Bk-Tenant-Id` 选择请求租户。单租户应用默认使用已认证的应用租户，显式传入时须与其一致。已认证用户须属于请求租户。

访问 `single` 空间时，请求租户须与空间归属一致。访问 `global` 空间时，须使用绑定的全租户应用。空间归属 `system`，资源按请求租户和已有授权隔离，空间及模板绑定仍须匹配。

global 空间须携带已认证的当前用户，创建人或操作人须与其一致。开放插件回调沿用回调认证。

global 空间非回调节点操作仅支持 retry、skip、callback、forced_fail、skip_exg、skip_cpg，非法动作返回业务码 400，不下发执行指令；skip_exg 必须提供 `flow_id`，skip_cpg 必须提供 `flow_ids` 和 `converge_gateway_id`，缺参返回业务码 400 且不下发。出线 ID 必须是字符串并属于当前节点，`skip_cpg` 的 `converge_gateway_id` 必须与当前节点配置的汇聚网关一致，否则返回业务码 400。任务或节点状态、类型不允许该操作时返回脱敏业务错误（业务码 400、`data=null`），不暴露内部引擎信息。

应用、请求租户或所需的用户身份校验失败时返回 HTTP 403。

### 资源描述

任务节点操作

### 输入通用参数说明
| 参数名称          | 参数类型   | 必须 | 参数说明                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | 是  | 应用ID(app id)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取     |
| bk_app_secret | string | 是  | 安全秘钥(app secret)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取 |


#### 接口参数
| 字段       | 类型     | 必选 | 描述  |
|----------|--------|----|-----|
| operator | string | 是  | 操作人 |

操作所需额外参数

| 操作类型        | 所需参数    | 类型          | 含义       | 示例                      |
|-------------|---------|-------------|----------|-------------------------|
| retry       | inputs  | json        | 重试节点输入   | {"param1": "value1"}    |
| callback    | data    | json/string | 回调数据     | "this is callback data" |
| forced_fail | ex_data | str         | 强制失败报错信息 | "forced fail by xxx"    |
| skip_exg    | flow_id | string      | 跳过的互斥网关连线 ID | {"flow_id": "flow_123"} |
| skip_cpg    | flow_ids、converge_gateway_id | list[string]、string | 跳过的并行网关连线 ID 列表、汇聚网关节点 ID | {"flow_ids": ["flow_1", "flow_2"], "converge_gateway_id": "gw_123"} |

### 特殊参数说明

#### 开放插件回调场景

当 `operation=callback` 且当前节点是通过标准运维开放插件网关回调时，请求体不再要求显式传入 `operator`，而是需要：

1. 在 Header 中传入 `X-Callback-Token`
2. 在请求体中传入开放插件回调数据

Header 示例：

| Header 名称        | 类型     | 必选 | 描述                       |
|-------------------|----------|------|----------------------------|
| X-Callback-Token  | string   | 是   | BKFlow 在 execute 时动态签发的回调令牌 |

开放插件回调请求体字段：

| 字段                | 类型     | 必选 | 描述 |
|---------------------|----------|------|------|
| open_plugin_run_id  | string   | 是   | 标准运维开放插件运行实例 ID |
| status              | string   | 是   | 回调状态，如 `SUCCEEDED` / `FAILED` |
| outputs             | dict     | 否   | 插件输出数据 |
| error_message       | string   | 否   | 失败原因 |
| truncated           | bool     | 否   | 输出是否被截断 |
| truncated_fields    | list     | 否   | 被截断的字段列表 |

开放插件回调字段会在转发到引擎前进行类型和必填校验；例如缺少 `status` 时返回 `code=400`，不会触发节点回调。

当 `operation=forced_fail` 成功时，关联开放插件运行实例的取消请求会异步投递；接口成功表示节点已进入强制失败状态，不表示远端插件实例已完成取消。


路径参数:

| 字段        | 类型     | 必选 | 描述                                       |
|-----------|--------|----|------------------------------------------|
| operation | string | 是  | 操作，支持 retry, skip, callback, forced_fail, skip_exg, skip_cpg |

### 请求参数示例
```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "bk_username or bk_token": "xxxx",
    "operator": "操作人"
}
```

开放插件 callback 示例：

```json
{
    "open_plugin_run_id": "8d3d6dc2f7cf4c5395b3a3c0ec5a37f1",
    "status": "SUCCEEDED",
    "outputs": {
        "job_instance_id": 1001
    }
}
```


### 返回结果示例

```json
{
    "result": true,
    "data": null,
    "message": "success",
    "trace_id": "3f16e62e57c543a9be6cff9556e48d07"
}
```
### 返回结果参数说明

| 字段      | 类型     | 描述                    |
|---------|--------|-----------------------|
| result  | bool   | 返回结果，true为成功，false为失败 |
| code    | int    | 返回码，0表示成功，其他值表示失败     |
| message | string | 错误信息                  |
| data    | dict   | 返回数据                  |
