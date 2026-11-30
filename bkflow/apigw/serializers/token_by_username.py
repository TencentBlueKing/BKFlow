"""
接入应用为指定用户申请 Token 的序列化器。

该模块不改变普通 apply_token 的请求协议，仅在独立接口中增加 username。
"""

import re

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from bkflow.apigw.serializers.token import ApiGwTokenSerializer, CompositeTokenSerializer

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.@+\-]+$")


class UsernameField(serializers.CharField):
    """校验作为票据主体的用户名。"""

    def __init__(self, **kwargs):
        kwargs.setdefault("max_length", 32)
        kwargs.setdefault("min_length", 1)
        kwargs.setdefault("trim_whitespace", True)
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        username = super().to_internal_value(data)
        if not USERNAME_PATTERN.fullmatch(username):
            raise serializers.ValidationError(_("username 包含非法字符"))
        return username


class ApiGwTokenByUsernameSerializer(ApiGwTokenSerializer):
    """旧单项申请格式，并将票据签发给指定用户。"""

    username = UsernameField(help_text=_("Token 被授权用户名"), required=True)


class CompositeTokenByUsernameSerializer(CompositeTokenSerializer):
    """组合申请格式，并将整张票据签发给指定用户。"""

    username = UsernameField(help_text=_("Token 被授权用户名"), required=True)
