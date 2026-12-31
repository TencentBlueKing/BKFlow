### 租户访问约束

开启多租户时，全租户应用须用 `X-Bk-Tenant-Id` 选择请求租户。单租户应用默认使用已认证的应用租户，显式传入时须与其一致。已认证用户须属于请求租户。

默认创建 single 空间。创建 global 空间须开启多租户和创建开关，由已认证的全租户应用显式选择 system，携带有效的 system 用户身份，且 app_code 须与调用应用一致。禁止传入 config.superusers。

### 资源描述

创建空间

### 输入通用参数说明
|   参数名称   |    参数类型  |  必须  |     参数说明     |
| ------------ | ------------ | ------ | ---------------- |
| bk_app_code   | string | 是 | 应用ID(app id)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取 |
| bk_app_secret | string | 是 | 安全秘钥(app secret)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取 |


#### 接口参数

多租户模式开启时必须传入已核实归属的 `tenant_id`；关闭时旧请求可省略或传入空字符串，使用 `default`。

| 字段  | 类型  | 必选  | 描述                                                                 |
| --- | --- | --- |--------------------------------------------------------------------|
|  name   |  string   |  是   | 空间名                                                                |
|  platform_url   |  string   |  是   | 空间平台服务地址                                                           |
|  desc |  string   |  否   | 空间描述                                                               |
|  app_code   |  string   |  是   | 空间所绑定的app_code, 后续该空间下的资源只有该app_code有权限操作和访问，目前仅允许使用发起请求的 app_code |
| tenant_id | string | 条件必填 | 租户 ID，最多 32 位；多租户开启时必填且必须等于应用本次请求租户；`tenant_mode` 为 `global` 时固定为 `system` |
| tenant_mode | string | 否 | `single`（默认）：单租户空间；`global`：全租户空间，仅多租户开启、归属 `system` 且全租户空间创建能力开启并完成身份核验时可用，当前默认关闭。创建 `global` 空间时 `config` 不能包含 `superusers` |
|  config   |  dict   |  否  | 空间创建时所携带的配置信息                                                      |

空间配额：同一应用最多可持有的空间数由部署配置 `BKAPP_MAX_SPACE_NUM_PER_APP` 控制（默认 100），创建前检查；达到或超过上限时返回 `app_code` 字段校验错误，错误信息包含实际上限，不写入空间或初始配置。


### config 说明
config 允许传入空间下的配置，现阶段支持的配置有:
```json
{
    "space_plugin_config": {},
    "token_expiration": "token的过期时间，格式如：1h,1m。 默认是1h",
    "token_auto_renewal": "是否开启自动续期，'true' or 'false'",
    "callback_hooks": {
        "url": "回调url，需要是网关url",
        "callback_types": [
            "template"
        ]
    },
    "uniform_api": "",
    "api_gateway_credential_name": "api gateway 所使用的凭证名称"
}
```


### 请求参数示例

```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "bk_username or bk_token": "xxxx",
    "name": "空间名",
    "platform_url": "http://www.tencent.com",
    "desc": "这是一段默认描述",
    "app_code": "bksops",
    "tenant_id": "tenant-a",
    "config": {}
}
```

### 返回结果示例

```json
{
    "result": true,
    "data": {
        "id": 3,
        "name": "空间名",
        "desc": "这是一段默认描述",
        "platform_url": "http://www.tencent.com",
        "app_code": "bksops",
        "create_type": "API"
    },
    "code": 0
}
```

### 返回结果参数说明

| 字段      | 类型     | 描述                    |
| ------- | ------ | --------------------- |
| result  | bool   | 返回结果，true为成功，false为失败 |
| code    | int    | 返回码，0表示成功，其他值表示失败     |
| message | string | 错误信息                  |
| data    | dict  | 返回数据                    |

### data
| 字段      | 类型     | 描述                    |
| ------- | ------ | --------------------- |
| id | int | 空间ID                |
| name | string | 空间名                |
| desc | string | 空间描述                  |
| platform_url | string | 空间服务地址                  |
| app_code    | string  | 空间描述     |
| create_type    | string  | 空间创建方式     |
| tenant_id | string | 空间所属租户 ID |
