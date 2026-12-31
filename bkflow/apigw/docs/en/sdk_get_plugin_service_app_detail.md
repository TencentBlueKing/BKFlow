### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Get plugin service application details (SDK endpoint)

### Common authentication parameters

| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### Permissions

This endpoint uses the default permissions. **BKFLOW-TOKEN is not required**.

### Endpoint parameters

| Field            | Type     | Required | Description       |
|---------------|--------|----|----------|
| plugin_code   | string | Yes  | Plugin code     |

### Request example

```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "plugin_code": "example_plugin"
}
```

### Response example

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


### Response parameters

| Field      | Type     | Description                    |
|---------|--------|-----------------------|
| result  | bool   | Operation result: true for success, false for failure |
| code    | string | Response code: 0 for success, any other value for failure     |
| message | string | Error message                  |
| data    | dict   | Response data                  |

#### Data fields

| Field            | Type      | Description          |
|---------------|---------|-------------|
| url           | string  | Default URL in the current environment  |
| urls          | list    | All URLs in the current environment |
| name          | string  | Plugin name        |
| desc          | string  | Plugin description        |
| updated       | string  | Update time        |
| apigw_name    | string  | API gateway name    |
| tag_info      | dict    | Basic plugin information      |
