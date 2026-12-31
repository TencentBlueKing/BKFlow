### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Get workflow operation records (SDK endpoint)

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
GET /sdk/template/{template_id}/get_template_operation_record/
```

### Response example

```json
{
     "result": true,
     "data": {
          "result": true,
          "message": "success",
          "data": [
               {
                    "id": 1,
                    "instance_id": 123,
                    "operate_type": "CREATE",
                    "operator": "admin",
                    "operate_source": "WEB",
                    "operate_date": "2024-12-15T21:10:43.284071+08:00",
                    "operate_type_name": "创建",
                    "operate_source_name": "app 页面",
                    "version": ""
               }
          ]
     },
     "code": "0",
     "message": ""
}
```

### Response parameters

| Field      | Type     | Description                    |
|---------|--------|-----------------------|
| result  | bool   | Operation result: true for success, false for failure |
| message | string | Response message                  |
| data    | dict   | Response data: list of operation records           |
| code    | string | Response status code                 |

#### data[data][item] fields

| Field                  | Type      | Description     |
|---------------------|---------|--------|
| id                  | int     | Record ID   |
| instance_id         | int     | Instance ID   |
| operate_type        | string  | Operation type   |
| operator            | string  | Operator    |
| operate_date        | string  | Operation time   |
| operate_source      | string  | Operation source   |
| operate_type_name   | string  | Operation type description |
| operate_source_name | string  | Operation source description |
| version             | string  | Workflow version   |
