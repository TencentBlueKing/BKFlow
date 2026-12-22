### 租户访问约束

开启多租户时，全租户应用须用 `X-Bk-Tenant-Id` 选择请求租户。单租户应用默认使用已认证的应用租户，显式传入时须与其一致。已认证用户须属于请求租户。

访问 `single` 空间时，请求租户须与空间归属一致。访问 `global` 空间时，须使用绑定的全租户应用。空间归属 `system`，资源按请求租户和已有授权隔离，空间及模板绑定仍须匹配。

此接口要求已认证用户。

### 资源描述

获取插件服务App详情（SDK接口）

### 输入通用参数说明

| 参数名称          | 参数类型   | 必须 | 参数说明                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | 是  | 应用ID(app id)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取     |
| bk_app_secret | string | 是  | 安全秘钥(app secret)，可以通过 蓝鲸开发者中心 -> 应用基本设置 -> 基本信息 -> 鉴权信息 获取 |

### 权限说明

该接口使用默认权限，**不需要 BKFLOW-TOKEN**。

### 接口参数

| 字段            | 类型     | 必选 | 描述       |
|---------------|--------|----|----------|
| plugin_code   | string | 是  | 插件代码     |

### 请求参数示例

```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "plugin_code": "example_plugin"
}
```

### 返回结果示例

```json
{
     "result": true,
     "message": "",
     "data": {
          "url": "http://example.com/",
          "urls": [
               "http://example.com/",
               "http://example.com/"
          ],
          "name": "示例插件",
          "desc": "插件描述",
          "updated": "2025-06-12 14:34:52 +0800",
          "apigw_name": "xxx",
          "tag_info": {
               "id": 4,
               "name": "未分类",
               "code_name": "OTHER",
               "priority": 1
          }
     },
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

| 字段            | 类型      | 描述          |
|---------------|---------|-------------|
| url           | string  | 当前环境下的默认地址  |
| urls          | list    | 当前环境下所有访问地址 |
| name          | string  | 插件名称        |
| desc          | string  | 插件描述        |
| updated       | string  | 更新时间        |
| apigw_name    | string  | API 网关名称    |
| tag_info      | dict    | 插件基本信息      |


