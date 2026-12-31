### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Get plugin logs

### Common authentication parameters

| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### HTTP header parameters

| Parameter         | Type   | Required | Description                                                       |
|--------------|--------|----|------------------------------------------------------------|
| BKFLOW-TOKEN | string | Yes  | Access token obtained from `/space/{space_id}/apply_token/`. This token verifies the user's permission to view the specified task. |


### Endpoint parameters


| Field          | Type     | Required   | Description               |
|-------------|--------|------|------------------|
| trace_id    | string | Yes    | Log trace_id identifier |
| scroll_id   | string | No    | Scrolling pagination identifier        |
| plugin_code | string | Yes    | Node code           |


### Response example
```json
{
     "result": true,
     "message": null,
     "data": {
          "logs": "",
          "total": 3,
          "dsl": "",
          "scroll_id": ""
     }
}
```

### Response parameters

| Field      | Type     | Description                    |
|---------|--------|-----------------------|
| result  | bool   | Operation result: true for success, false for failure |
| message | string | Error message                  |
| data    | dict   | Response data                  |


#### data[item]

| Field                 | Type       | Description                |
|--------------------|----------|-------------------|
| logs               | string   | Log information              |
| total              | int      | Total log count              |
| dsl                | string   | 	DSL query          |
| scroll_id          | string   | Pagination identifier; supply it to retrieve the next page |
