# -*- coding: utf-8 -*-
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

import json

import pytest

from bkflow.contrib.init_tenant.attribution import _signer
from bkflow.statistics.conf import StatisticsSettings


@pytest.fixture
def signed_mapping(tmp_path, settings):
    """使用测试用内部认证配置构造 Interface 下发的清单。"""
    settings.APP_INTERNAL_TOKEN = "engine-test-key"

    def write(single, shared=(), engine=None):
        path = tmp_path / "mapping.json"
        data = {"engine_id": engine or StatisticsSettings.get_engine_id(), "single": single, "global": list(shared)}
        signed = _signer(settings.APP_INTERNAL_TOKEN).sign_object(data)
        path.write_text(json.dumps({"signed_mapping": signed}), encoding="utf-8")
        return str(path)

    return write
