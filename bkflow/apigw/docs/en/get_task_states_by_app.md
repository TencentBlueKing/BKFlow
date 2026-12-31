### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

In global spaces, the verified user, global application, space binding and template binding must all match.

### Resource description

Get task status with bk_app_code authorization

This endpoint returns status for tasks created from templates bound to a bk_app_code. The requester's bk_app_code must match the code bound to the task's template.

**Note: user authentication is required.**

### Common authentication parameters
|   Parameter   |    Type  |  Required  |     Description     |
| ------------ | ------------ | ------ | ---------------- |
| bk_app_code   | string | Yes | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |
| bk_app_secret | string | Yes | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |
| bk_username   | string | Yes | Username for user authentication |

Path parameters:

| Field  | Type  | Required  | Description  |
| --- | --- | --- | --- |
|  task_id   |  int   |  Yes  |  Task ID |

### Permissions

- The task must have been created from a template bound to a bk_app_code.
- The requester's bk_app_code must match the code bound to the task's template.
- User authentication is required.

### Response example

```json
{
    "result": true,
    "data": {
        "id": "ne7b82d4b9fd3378b93f97c2222a4b62",
        "state": "FINISHED",
        "root_id:": "ne7b82d4b9fd3378b93f97c2222a4b62",
        "parent_id": "ne7b82d4b9fd3378b93f97c2222a4b62",
        "version": "va054509441974d90bb82390de3320743",
        "loop": 1,
        "retry": 0,
        "skip": false,
        "error_ignorable": false,
        "error_ignored": false,
        "children": {
            "n112ae5c16c233efa5f3bff5b6c6375b": {
                "id": "n112ae5c16c233efa5f3bff5b6c6375b",
                "state": "FINISHED",
                "root_id:": "ne7b82d4b9fd3378b93f97c2222a4b62",
                "parent_id": "ne7b82d4b9fd3378b93f97c2222a4b62",
                "version": "v5fc1c39bf2d5408a8c6dab13708ba54c",
                "loop": 1,
                "retry": 0,
                "skip": false,
                "error_ignorable": false,
                "error_ignored": false,
                "children": {},
                "elapsed_time": 0,
                "start_time": "2023-06-15 17:29:41 +0800",
                "finish_time": "2023-06-15 17:29:41 +0800"
            }
        },
        "elapsed_time": 0,
        "start_time": "2023-06-15 17:29:41 +0800",
        "finish_time": "2023-06-15 17:29:41 +0800"
    },
    "message": ""
}
```

### Error response examples

The task's template is not bound to a bk_app_code:
```json
{
    "result": false,
    "message": "Template associated with task is not bindedto any bk_app_code. task_id=10, template_id=3"
}
```

bk_app_code mismatch:
```json
{
    "result": false,
    "message": "The current application does not have permission to operate this task, app=other_app, template bindedapp=your_app"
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

| Field              | Type     | Description        |
|-----------------|--------|-----------|
| id              | string | Task instance ID    |
| state           | string | Task status      |
| root_id         | string | Root task ID     |
| parent_id       | string | Parent task ID     |
| version         | string | Task version      |
| loop            | int    | Task loop count    |
| retry           | int    | Task retry count    |
| skip            | bool   | Whether the task was skipped    |
| error_ignorable | bool   | Whether task errors are ignored  |
| error_ignored   | bool   | Whether task errors are ignored  |
| children        | dict   | Node status list    |
| elapsed_time    | int    | Task duration in seconds |
| start_time      | string | Task start time    |
| finish_time     | string | Task end time    |
