### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Get task node logs

### Common authentication parameters

| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### HTTP header parameters

| Parameter         | Type   | Required | Description                                                       |
|--------------|--------|----|------------------------------------------------------------|
| BKFLOW-TOKEN | string | Yes  | Access token obtained from `/space/{space_id}/apply_token/`. This token verifies the user's permission to view the specified task. |

### Path parameters

| Field        | Type     | Required | Description   |
|-----------|--------|----|------|
| task_id   | string | Yes  | Task ID |
| node_id   | string | Yes  | Node ID |
| version   | string | Yes  | Node version |

### Endpoint parameters

| Field        | Type  | Required | Description   |
|-----------|-----|----|------|
| page      | int | No  | Page number   |
| page_size | int | No  | Items per page |
| space_id  | int | Yes  | Space ID |

### Response example

```json
{
     "result": true,
     "message": "success",
     "data": "",
     "page": {
          "page": 1,
          "page_size": 30,
          "total": 0
     }
}
```

### Response parameters

| Field      | Type     | Description                    |
|---------|--------|-----------------------|
| result  | bool   | Operation result: true for success, false for failure |
| message | string | Error message                  |
| data    | dict   | Response data                  |
| page    | dict   | Pagination information                |
