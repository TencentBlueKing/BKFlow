### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

### Resource description

Delete a space variable

### Common authentication parameters
| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

#### Path parameters

| Field          | Type    | Required  | Description    |
|-------------|-------|-----|-------|
| space_id    | int   | Yes   | Space ID  |
| variable_id | int   | Yes   | Variable ID  |


### Response example

```json
{
    "result": true,
    "code": 0,
    "message": "变量删除成功"
}
```

### Response parameters

| Field          | Type       | Description                      |
|-------------|----------|-------------------------|
| result      | bool     | Operation result: true for success, false for failure   |
| code        | int      | Response code: 0 for success, any other value for failure       |
| message     | string   | Operation result message                  |
