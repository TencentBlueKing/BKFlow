### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

### Resource description

Delete a tag

### Common authentication parameters

| Parameter | Type | Required | Description |
| --- | --- | --- | --- |
| bk_app_code | string | Yes | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |
| bk_app_secret | string | Yes | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

#### Endpoint parameters

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| label_id | int | Yes | Tag ID (path parameter) |

### Notes

- Deleting a root tag also deletes all its child tags.
- Before deletion, the task module is called to delete task-tag associations. If that call fails, deletion fails and returns the corresponding error.

### Request example

```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "bk_username or bk_token": "xxxx"
}
```

### Response example

```json
{
    "result": true,
    "data": {},
    "code": 0
}
```

### Response parameters

| Field | Type | Description |
| --- | --- | --- |
| result | bool | Operation result: true for success, false for failure |
| code | int | Response code: 0 for success, any other value for failure |
| message | string | Error message |
| data | dict | Response data |
