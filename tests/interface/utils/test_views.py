"""验证共享视图的异常响应格式。"""

import pytest
from rest_framework.exceptions import ErrorDetail, ValidationError
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory

from bkflow.utils.views import SimpleGenericViewSet


@pytest.mark.parametrize(
    "payload, code, message",
    [
        (ValidationError("invalid reference", code="invalid_ref").detail, "invalid_ref", "invalid reference"),
        ({"detail": ErrorDetail("denied", code="forbidden")}, "forbidden", "denied"),
        ({"detail": "failed", "code": 123, "data": {"id": 1}}, 123, "failed"),
        ({"code": ["required"]}, 500, "{'code': ['required']}"),
        ([], 500, "Error from API exception"),
        (["first", "second"], 500, "first"),
    ],
)
def test_finalize_exception_response(payload, code, message):
    """列表和字典异常保留原始数据和错误码。"""
    view = SimpleGenericViewSet()
    view.headers = {}
    request = APIRequestFactory().get("/")
    request.query_params = request.GET
    request.data = {}
    response = view.finalize_response(request, Response(payload, status=400, exception=True))
    assert response.status_code == 200
    assert response.data == {"result": False, "code": code, "message": message, "data": payload}
