### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Get workflow settings for a space (SDK endpoint)

### Common authentication parameters

| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### HTTP header parameters

| Parameter         | Type   | Required | Description                                                       |
|--------------|--------|----|------------------------------------------------------------|
| BKFLOW-TOKEN | string | Yes  | Access token obtained from `/space/{space_id}/apply_token/`. This token verifies the user's permission to view the specified template. |

### Path parameters

| Field         | Type     | Required | Description    |
|------------|--------|----|-------|
| template_id | string | Yes  | Workflow template ID |

### Endpoint parameters

None

### Request example

```
GET /sdk/template/{template_id}/get_space_related_configs/
```

### Response example

```json
{
    "result": true,
    "data": {
        "gateway_expression": "boolrule",
        "uniform_api": {
            "enabled": true,
            "config": "配置信息"
        }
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

| Field                  | Type       | Description            |
|---------------------|----------|---------------|
| gateway_expression  | string   | Gateway expression configuration       |
| uniform_api         | dict     | Uniform API configuration |
