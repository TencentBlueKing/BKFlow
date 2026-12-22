### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Get variable reference statistics (SDK endpoint)

### Common authentication parameters

| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### HTTP header parameters

| Parameter         | Type   | Required | Description                                                       |
|--------------|--------|----|------------------------------------------------------------|
| BKFLOW-TOKEN | string | Yes  | Access token obtained from `/space/{space_id}/apply_token/`. This token verifies the user's permission to access the specified space. |

### Endpoint parameters

| Field          | Type   | Required  | Description          |
|-------------|------|-----|-------------|
| constants   | dict | Yes   | Global variables defined in the workflow  |
| activities  | dict | Yes   | Activity nodes in the workflow    |
| gateways    | dict | Yes   | Gateway nodes in the workflow    |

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
            "value": "value1"
        }
    },
    "activities": {},
    "gateways": {}
}
```

### Response example

```json
{
     "result": true,
     "data": {
          "defined": {
               "var1": {
                    "activities": ["node1", "node2"],
                    "conditions": [],
                    "constants": []
               }
          },
          "nodefined": {
               "${undefined_var}": {
                    "activities": ["node3"],
                    "conditions": [],
                    "constants": []
               }
          }
     },
     "code": "0",
     "message": ""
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

| Field       | Type   | Description                    |
|----------|------|-----------------------|
| defined  | dict | Defined variables and their reference locations          |
| nodefined | dict | Undefined variables and their reference locations          |

#### defined[node_key] and nodefined[node_key] fields

| Field        | Type     | Description                    |
|-----------|--------|-----------------------|
| activities | list | IDs of activity nodes referencing the variable        |
| conditions | list | IDs of condition nodes referencing the variable        |
| constants  | list | IDs of other constants referencing the variable        |
