"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited,
a Tencent company. All rights reserved.
Licensed under the MIT License (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on
an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND,
either express or implied. See the License for the
specific language governing permissions and limitations under the License.

We undertake not to change the open source license (MIT license) applicable

to the current version of the project delivered to anyone in the future.
"""

from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from drf_yasg.utils import swagger_auto_schema
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from bkflow.permission.exceptions import TokenRenewalException
from bkflow.permission.models import Token
from bkflow.space.tenant import TenantScopeMixin
from bkflow.utils.views import ReadOnlyViewSet


class TokenSerializer(serializers.ModelSerializer):
    class Meta:
        model = Token
        fields = ["id", "token", "space_id", "user", "expired_time"]


class TokenViewSet(TenantScopeMixin, ReadOnlyViewSet):
    queryset = Token.objects.all()
    serializer_class = TokenSerializer

    def get_queryset(self):
        """只暴露当前登录用户自己的有效票据。"""
        queryset = super().get_queryset().filter(expired_time__gt=timezone.now())
        request = getattr(self, "request", None)
        user = getattr(request, "user", None)
        if user is None:
            return queryset
        username = getattr(user, "username", None)
        if not username:
            return queryset.none()
        return queryset.filter(user=username)

    @swagger_auto_schema(
        method="POST",
        operation_summary="续期",
    )
    @action(methods=["POST"], detail=True)
    def renewal(self, request, *args, **kwargs):
        obj = self.get_object()

        if request.user.username != obj.user:
            raise TokenRenewalException(_("Token 续期失败，当前续期的用户与正在登录的用户不一致"))

        result, message = obj.renewal()
        expired_time = obj.expired_time
        if result and timezone.is_aware(expired_time):
            expired_time = timezone.make_naive(expired_time, timezone.get_default_timezone())

        return Response({"result": result, "message": message, "expired_time": expired_time})
