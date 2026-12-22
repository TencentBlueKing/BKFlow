### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Get plugin tag categories (SDK endpoint)

### Common authentication parameters

| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### Permissions

This endpoint uses the default permissions. **BKFLOW-TOKEN is not required**.

### Endpoint parameters

None

### Request example

```
GET /sdk/plugin_service/tags/
```

### Response example

```json
{
    "result": true,
    "data": [
        {
            "id": 1,
            "name": "Tag1",
            "code_name": "tag1",
            "priority": 1
        }
    ],
    "code": "0",
    "message": ""
}
```

### Response parameters

| Field        | Type       | Description                    |
|-----------|----------|-----------------------|
| result    | bool     | Operation result: true for success, false for failure |
| code      | string   | Response code: 0 for success, any other value for failure     |
| message   | string   | Error message                  |
| data      | list     | Response data: tag list             |

#### data[item] fields

| Field          | Type     | Description   |
|-------------|--------|------|
| id          | int    | Tag ID |
| name        | string | Tag name |
| code_name   | string | Tag code |
| priority    | int    | Priority  |
