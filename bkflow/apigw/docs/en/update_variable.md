### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

### Resource description

Update a space variable


### Common authentication parameters
| Parameter          | Type     | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### Path parameters

| Parameter        | Type      | Required  | Description         |
|-------------|---------|-----|--------------|
| space_id    | int     | Yes   | Space ID         |
| variable_id | int     | Yes   | Variable ID         |

#### Request body

| Field            | Type       | Required  | Description                               |
|---------------|----------|-----|----------------------------------|
| name          | string   | No   | Variable name                              |
| key           | string   | No   | Variable key; must be unique within the space                   |
| variable_type | string   | No   | Variable type: space (space-level) or scope (scope-level) |
| value         | string   | No   | Variable value                              |
| desc          | string   | No   | Variable description                             |

### variable_type parameter

The `variable_type` parameter specifies the variable scope. Currently, the space type is supported.


### Request example

```json
{
    "name": "新的数据库连接地址",
    "desc": "更新后的数据库连接地址描述",
    "variable_type": "space",
    "value": "new-db-host:3306"
}
```

### Response example

```json
{
    "result": true,
    "code": 0,
    "data": {
        "id": 1,
        "space_id": 6,
        "name": "新的数据库连接地址",
        "key": "db_host",
        "variable_type": "space",
        "value": "new-db-host:3306",
        "desc": "更新后的数据库连接地址描述",
        "creator": "admin",
        "create_at": "2024-01-15T10:30:00.000000+08:00",
        "updated_by": "admin",
        "update_at": "2024-01-15T11:30:00.000000+08:00"
    }
}
```

### Response parameters

| Field      | Type     | Description                    |
|---------|--------|-----------------------|
| result  | bool   | Operation result: true for success, false for failure |
| code    | int    | Response code: 0 for success, any other value for failure     |
| message | string | Error message                  |
| data    | dict   | Response data                  |

#### data[item]

| Field            | Type      | Description          |
|---------------|---------|-------------|
| id            | int     | Variable ID        |
| space_id      | int     | Space ID        |
| name          | string  | Variable name         |
| key           | string  | Variable key       |
| variable_type | string  | Variable type        |
| value         | string  | Variable value         |
| desc          | string  | Variable description        |
| creator       | string  | Created by         |
| create_at     | string  | Creation time        |
| updated_by    | string  | Last updated by       |
| update_at     | string  | Last update time      |
