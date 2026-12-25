"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

from unittest.mock import patch

import pytest

from bkflow.space.configs import UniformApiConfig

META_URL = "https://bkapi.example.com/stage/plugin-gateway/plugins/?plugin_source=builtin"
CATEGORY_URL = "https://bkapi.example.com/stage/plugin-gateway/categories/?plugin_source=builtin"


def api_entry(display_name, source_key):
    return {
        "meta_apis": META_URL,
        "api_categories": CATEGORY_URL,
        "display_name": display_name,
        "source_key": source_key,
    }


@pytest.mark.django_db
class TestUniformApiConfigAllowsSharedSourceKey:
    """插件管理统一以 api_key 作来源标识，不再要求配置里的 source_key 唯一。"""

    @patch("bkflow.space.configs.check_url_from_apigw", return_value=True)
    def test_two_api_keys_sharing_source_key_are_valid(self, mock_check_url):
        """两个 api_key 配同一个 source_key（线上常见形态）应能通过校验。"""
        value = {
            "api": {
                "sops_builtin": api_entry("标准运维内置插件", "bkfara"),
                "sops_third_party": api_entry("标准运维第三方插件", "bkfara"),
            }
        }

        assert UniformApiConfig.validate(value) is True

    @patch("bkflow.space.configs.check_url_from_apigw", return_value=True)
    def test_none_source_key_is_valid(self, mock_check_url):
        """source_key 为空时仍合法，老链路回退用 api_key。"""
        value = {"api": {"default": api_entry("BkIncident", None)}}

        assert UniformApiConfig.validate(value) is True
