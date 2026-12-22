### 租户访问约束

开启多租户时，全租户应用须用 `X-Bk-Tenant-Id` 选择请求租户。单租户应用默认使用已认证的应用租户，显式传入时须与其一致。已认证用户须属于请求租户。

访问 `single` 空间时，请求租户须与空间归属一致。访问 `global` 空间时，须使用绑定的全租户应用。空间归属 `system`，资源按请求租户和已有授权隔离，空间及模板绑定仍须匹配。

### 资源描述

应用空间 webhook 配置

### 输入通用参数说明
| 参数名称          | 参数类型   | 必须 | 参数说明                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | 是  | 应用ID(app id)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取     |
| bk_app_secret | string | 是  | 安全秘钥(app secret)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取 |

#### 接口参数

| 字段       | 类型   | 必选 | 描述                                                            |
|----------|------|----|---------------------------------------------------------------|
| webhooks | list | 是  | webhook 列表，列表中的每个元素对应一份 webhook 配置，每次调用会对当前空间的 webhook 配置进行覆盖 |

#### webhook 配置说明
| 字段         | 类型     | 必选 | 描述                                                                                                                                                    |
|------------|--------|----|-------------------------------------------------------------------------------------------------------------------------------------------------------|
| code       | string | 是  | webhook 编码，需唯一                                                                                                                                        |
| name       | string | 是  | webhook 名称                                                                                                                                            |
| endpoint   | string | 是  | webhook 请求地址                                                                                                                                          |
| events     | list   | 是  | webhook 订阅的事件列表, 支持的事件有: template_update，template_create，template_release，task_failed，task_finished，task_create，task_paused，task_resumed，task_revoked |
| extra_info | json   | 否  | 额外扩展信息                                                                                                                                                |

### 请求参数示例

```json
{
    "webhooks": [
        {
            "code": "webhook1",
            "name": "webhook1",
            "endpoint": "http://webhook1.com",
            "events": ["template_update", "template_create", "template_release"]
        },
        {
            "code": "webhook2",
            "name": "webhook2",
            "endpoint": "http://webhook2.com",
            "events": ["task_failed", "task_finished", "task_create", "task_paused", "task_resumed", "task_revoked"]
        }
    ]
}
```

### 携带额外参数示例
```json
{
     "webhooks": [
          {
               "code": "webhook1",
               "name": "webhook1",
               "endpoint": "http://webhook1.com",
               "events": ["template_update","template_create"],
               "extra_info": {
                    "authorization": {
                         "type": "basic",
                         "username": "123",
                         "password": "123",
                         "token": "123"
                    },
                    "headers": [
                         {
                              "key": "Content-Type",
                              "value": "application/json",
                              "doc": ""
                         }
                    ],
                    "timeout": 10,
                    "retry_times": 2,
                    "interval": 60
               }
          }
     ]
}
```

### 返回结果示例

```json
{
    "result": true,
    "message": "success",
    "data": {},
    "code": 0
}
```

### 返回结果参数说明

| 字段      | 类型     | 描述                    |
|---------|--------|-----------------------|
| result  | bool   | 返回结果，true为成功，false为失败 |
| code    | int    | 返回码，0表示成功，其他值表示失败     |
| message | string | 错误信息                  |
| data    | dict   | 返回数据                  |