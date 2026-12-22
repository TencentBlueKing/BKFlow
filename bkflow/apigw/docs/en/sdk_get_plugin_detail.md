### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Get built-in plugin configuration details (SDK endpoint)

### Common authentication parameters

| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### HTTP header parameters

| Parameter         | Type   | Required | Description                                                       |
|--------------|--------|----|------------------------------------------------------------|
| BKFLOW-TOKEN | string | Yes  | Access token obtained from `/space/{space_id}/apply_token/`. This token verifies the user's permission to access the specified space. |

### Path parameters

| Field       | Type     | Required | Description     |
|----------|--------|----|--------|
| plugin_id | string | Yes  | Plugin code |

### Endpoint parameters

| Field         | Type      | Required | Description        |
|------------|---------|----|-----------|
| space_id   | int     | Yes  | Space ID      |
| version    | string  | No  | Plugin version      |

### Request example

```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "space_id": 1,
    "version": "1.0.0"
}
```

### Response example

```json
{
    "result": true,
    "data": {
        "code": "example_plugin",
        "name": "示例插件",
        "version": "1.0.0",
        "desc": "插件描述",
        "inputs": {
            "input1": {
                "type": "string",
                "label": "输入1",
                "required": true
            }
        },
        "outputs": {
            "output1": {
                "type": "string",
                "label": "输出1"
            }
        },
        "group_name": "分组名称",
        "status": true
    },
    "message": "",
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

| Field        | Type     | Description       |
|-----------|--------|----------|
| code      | string | Plugin code     |
| name      | string | Plugin name     |
| version   | string | Plugin version     |
| desc      | string | Plugin description     |
| inputs    | dict   | Input parameter definitions   |
| outputs   | dict   | Output parameter definitions   |
| group_name | string | Group name     |
| status    | bool   | Whether enabled     |
