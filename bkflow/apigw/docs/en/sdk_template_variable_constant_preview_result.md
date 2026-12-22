### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Preview resolved workflow constants (SDK endpoint)

### Common authentication parameters

| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### Permissions

This endpoint uses the default permissions. **BKFLOW-TOKEN is not required**.

### Endpoint parameters

| Field        | Type   | Required | Description       |
|-----------|------|----|----------|
| constants  | dict | Yes  | Workflow constant definitions   |
| extra_data | dict | No  | Additional data for resolving constants |

### constants parameter

Example constants format:
```json
{
    "var1": {
        "key": "var1",
        "name": "变量1",
        "value": "${var2}",
        "source_type": "custom"
    }
}
```

### Request example

```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "bk_username or bk_token": "xxxx",
    "constants": {
        "var1": {
            "key": "var1",
            "name": "变量1",
            "value": "value1",
            "source_type": "custom"
        }
    },
    "extra_data": {}
}
```

### Response example

```json
{
    "result": true,
    "data": {
        "var1": "resolved_value1"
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
| data    | dict   | Response data: variable names mapped to resolved values |
