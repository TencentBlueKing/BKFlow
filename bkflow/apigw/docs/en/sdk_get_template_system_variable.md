### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Get system variables (SDK endpoint)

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
GET /sdk/template/variable/system_variable/
```

### Response example

```json
{
    "result": true,
    "data": {
        "${_system.task_name}": {
            "key": "${_system.task_name}",
            "name": "任务名称",
            "index": -1,
            "desc": "",
            "show_type": "hide",
            "source_type": "system",
            "source_tag": "",
            "source_info": {},
            "custom_type": "",
            "value": "",
            "hook": false,
            "validation": ""
        },
        "${_system.task_id}": {
            "key": "${_system.task_id}",
            "index": -2,
            "name": "任务ID",
            "desc": "",
            "show_type": "hide",
            "source_type": "system",
            "source_tag": "",
            "source_info": {},
            "custom_type": "",
            "value": "",
            "hook": false,
            "validation": ""
        },
        "${_system.task_start_time}": {
            "key": "${_system.task_start_time}",
            "name": "任务开始时间",
            "index": -3,
            "desc": "",
            "show_type": "hide",
            "source_type": "system",
            "source_tag": "",
            "source_info": {},
            "custom_type": "",
            "value": "",
            "hook": false,
            "validation": ""
        },
        "${_system.operator}": {
            "key": "${_system.operator}",
            "name": "任务的执行人（点击开始执行的人员）",
            "index": -4,
            "desc": "",
            "show_type": "hide",
            "source_type": "system",
            "source_tag": "",
            "source_info": {},
            "custom_type": "",
            "value": "",
            "hook": false,
            "validation": ""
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
| data    | dict   | Response data: system variable dictionary            |

#### data[item] fields

| Field                         | Type      | Description         |
|----------------------------|---------|------------|
| ${_system.task_name}       | string  | System variable: task name   |
| ${_system.task_id}         | string  | System variable: task ID   |
| ${_system.task_start_time} | string  | System variable: task start time |
| ${_system.operator}        | string  | System variable: task executor  |



#### ${_system.task_name}[messages] fields

| Field          | Type      | Description                     |
|-------------|---------|------------------------|
| key         | string  | Variable key                   |
| name        | string  | Variable name                   |
| desc        | string  | Variable description                   |
| index       | integer | Display order among frontend global variables; lower values come first     |
| show_type   | string  | Display type: hide / show |
| source_type | string  | Source type: system (system variable)      |
| source_tag  | string  | Source tag                   |
| source_info | object  | Source information                   |
| custom_type | string  | Custom type                  |
| value       | string  | Variable value                    |
| hook        | bool    | Whether hooks are enabled               |
| validation  | string  | Validation rules                   |
