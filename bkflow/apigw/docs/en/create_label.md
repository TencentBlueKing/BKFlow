### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

### Resource description

Create a tag

### Common authentication parameters

| Parameter | Type | Required | Description |
| --- | --- | --- | --- |
| bk_app_code | string | Yes | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |
| bk_app_secret | string | Yes | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

#### Endpoint parameters

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| name | string | Yes | Tag name. Supports `parent/child`: supplying `a/b` creates or reuses the root tag `a` and creates child tag `b` under it. |
| color | string | Yes | Tag color, such as `#ffffff` |
| label_scope | list | Yes | Tag scopes (multiple allowed): `task`, `template` |
| description | string | No | Tag description |


### Request example

```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "bk_username or bk_token": "xxxx",
    "name": "标签名",
    "color": "#ffffff",
    "label_scope": ["task"],
    "description": "",
}
```

### Response example

```json
{
    "result": true,
    "data": {
        "id": 1,
        "name": "标签名",
        "creator": "tester",
        "updated_by": "tester",
        "space_id": 1,
        "color": "#ffffff",
        "description": "",
        "created_at": "2024-08-02T08:53:20.173Z",
        "updated_at": "2024-08-02T08:53:20.173Z",
        "label_scope": ["task"],
        "is_default": false,
        "has_children": false,
        "full_path": "标签名",
        "parent_id": null
    },
    "code": 0,
    "message": "success"
}
```

### Response parameters

| Field | Type | Description |
| --- | --- | --- |
| result | bool | Operation result: true for success, false for failure |
| code | int | Response code: 0 for success, any other value for failure |
| message | string | Error message |
| data | dict | Response data |

#### data

| Field | Type | Description |
| --- | --- | --- |
| id | int | Tag ID |
| name | string | Tag name |
| creator | string | Created by |
| updated_by | string | Updated by |
| space_id | int | Space ID (may be -1 for default tags) |
| color | string | Tag color |
| description | string | Tag description |
| created_at | string | Creation time |
| updated_at | string | Update time |
| label_scope | list | Tag scopes |
| is_default | bool | Whether this is a default tag |
| has_children | bool | Whether it has child tags |
| full_path | string | Full tag path, such as `parent/child` |
| parent_id | int/null | Parent tag ID |
