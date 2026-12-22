### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

### Resource description

Get task node details

### Common authentication parameters
| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

#### Endpoint parameters

| Field                   | Type     | Required | Description                                                         |
|----------------------|--------|----|------------------------------------------------------------|
| loop                 | int    | No  | Retrieve data from the specified loop; defaults to the latest loop                       |
| component_code       | string | No  | Plugin code of the node, used to format outputs; outputs are unformatted by default                   |
| include_snapshot_config | bool | No  | Whether data includes the node configuration snapshot (snapshot_config); default: false         |

### Response example

```json
{
    "result": true,
    "data": {
        "name": "定时",
        "error_ignorable": false,
        "state": "READY",
        "inputs": {
            "bk_timing": "30",
            "force_check": true
        },
        "outputs": [],
        "ex_data": ""
    },
    "message": ""
}
```

### Response parameters

| Field      | Type     | Description                    |
|---------|--------|-----------------------|
| result  | bool   | Operation result: true for success, false for failure |
| code    | int    | Response code: 0 for success, any other value for failure     |
| message | string | Error message                  |
| data    | dict   | Response data                  |

#### Data fields

| Field              | Type     | Description                                           |
|-----------------|--------|----------------------------------------------|
| name            | string | Node name                                         |
| error_ignorable | bool   | Whether node failures can be ignored                                    |
| state           | string | Node status                                         |
| inputs          | dict   | Node input parameters                                       |
| outputs         | list   | Node output parameters                                       |
| ex_data         | string | Error message when node execution fails                                 |
| snapshot_config | dict   | Node configuration snapshot, returned only when include_snapshot_config=true; null if retrieval fails |
