### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Get workflow variable types (SDK endpoint)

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
GET /sdk/template/variable/
```

### Response example

```json
{
     "result": true,
     "data": [
          {
               "code": "input",
               "name": "输入",
               "description": "输入变量",
               "form": "",
               "meta_tag": "",
               "tag": "",
               "type": "input"
          },
          {
               "code": "output",
               "name": "输出",
               "description": "输出变量",
               "form": "",
               "meta_tag": "",
               "tag": "",
               "type": "output"
          }
     ],
     "message": "",
     "code": "0"
}
```

### Response parameters

| Field      | Type     | Description                    |
|---------|--------|-----------------------|
| result  | bool   | Operation result: true for success, false for failure |
| code    | string | Response code: 0 for success, any other value for failure     |
| message | string | Error message                  |
| data    | list   | Response data: variable type list            |

#### data[item] fields

| Field           | Type        | Description         |
|--------------|-----------|------------|
| code         | string    | Variable type code     |
| name         | string    | Variable type name     |
| description  | string    | Variable description       |
| form         | string    | Form path       |
| meta_tag     | string    | Variable meta_tag |
| tag          | string    | Variable tag      |
| type         | string    | Variable type       |
