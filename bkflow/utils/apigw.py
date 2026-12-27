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

import re
from urllib.parse import urlparse

from django.conf import settings


def check_url_from_apigw(url: str) -> bool:
    if settings.SKIP_APIGW_CHECK is True:
        return True
    if url is None:
        return False
    parsed = urlparse(url)
    # 拒绝非 HTTP(S) 和 userinfo 形式；否则 `bkapi.example.com@evil.com`
    # 会通过 netloc 前缀匹配，却把请求和凭据发给 evil.com。
    if parsed.scheme.lower() not in ("http", "https") or parsed.username or parsed.password:
        return False
    hostname = parsed.hostname or ""
    pattern = getattr(settings, "BK_APIGW_NETLOC_PATTERN", None)
    if not pattern:
        return False
    # 兼容历史 pattern 中带 path 的写法，但必须整段匹配，不能只看前缀。
    netloc_with_path = hostname + parsed.path
    if re.fullmatch(pattern, hostname) or re.fullmatch(pattern, netloc_with_path):
        return True
    # 仅为存量前缀式 pattern 提供显式兼容开关；默认关闭，避免
    # bkapi.example.com.evil.com 这类后缀拼接通过。
    if getattr(settings, "BK_APIGW_NETLOC_PATTERN_ALLOW_PREFIX", False) is True:
        return bool(re.match(pattern, hostname) or re.match(pattern, netloc_with_path))
    return False
