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

Interface 从有效空间和模块路由生成引擎专用的归属清单。
"""

import json
from pathlib import Path

from django.conf import settings
from django.core import signing
from django.core.management.base import CommandError

from bkflow.statistics.conf import StatisticsSettings

SIGNING_SALT = "bkflow.tenant-attribution.v1"


def valid_tenant(value):
    """拒绝占用空白、截断或无法存入目标列的归属。"""
    return isinstance(value, str) and bool(value) and value == value.strip() and len(value) <= 32


def _signer(key):
    if not key:
        raise CommandError("缺少引擎内部认证配置")
    return signing.Signer(key=key, salt=SIGNING_SALT, fallback_keys=[])


def export_mapping(engine_id, path):
    """仅导出路由到目标引擎的空间，global 只登记 ID，绝不下发统一回填值。"""
    from bkflow.admin.models import ModuleInfo, ModuleType
    from bkflow.space.models import Space

    routes = dict(ModuleInfo.objects.filter(type=ModuleType.TASK.value).values_list("space_id", "code"))
    tokens = set(ModuleInfo.objects.filter(type=ModuleType.TASK.value, code=engine_id).values_list("token", flat=True))
    if len(tokens) != 1:
        raise CommandError("目标引擎不存在或同一引擎标识对应多个认证配置")
    single, global_ids = {}, []
    spaces = Space.objects.filter(is_deleted=False).order_by("pk").values_list("pk", "tenant_mode", "tenant_id")
    for pk, mode, tenant in spaces.iterator():
        if routes.get(pk, routes.get(0)) != engine_id:
            continue
        if mode == "single" and valid_tenant(tenant):
            single[str(pk)] = tenant
        elif mode == "global" and tenant == "system":
            global_ids.append(pk)
        else:
            raise CommandError(f"请先核实空间 {pk} 的模式与归属")
    data = {"engine_id": engine_id, "single": single, "global": global_ids}
    signed = _signer(tokens.pop()).sign_object(data)
    try:
        with Path(path).open("x", encoding="utf-8") as stream:
            json.dump({"signed_mapping": signed}, stream)
    except OSError as exc:
        raise CommandError(f"无法新建映射文件: {exc}") from exc
    return {"single_spaces": len(single), "global_spaces": len(global_ids)}


def load_mapping(path, *, require_verified):
    """正式写入和收紧核验仅使用 Interface 出具的本引擎清单。旧格式只用于预演。"""
    try:
        with Path(path).open(encoding="utf-8-sig") as source:
            raw = json.load(source)
        if not isinstance(raw, dict) or not raw:
            raise ValueError("映射必须是非空对象")
        global_ids = set()
        if "signed_mapping" in raw:
            data = _signer(settings.APP_INTERNAL_TOKEN).unsign_object(raw["signed_mapping"])
            if data["engine_id"] != StatisticsSettings.get_engine_id():
                raise CommandError("空间映射与当前引擎不一致")
            raw = data["single"]
            global_ids = set(data["global"])
        elif require_verified:
            raise CommandError("请使用 Interface 的 --export-engine 导出已核实的引擎映射")
        mapping = {}
        for key, value in raw.items():
            if not key.isdigit() or int(key) <= 0 or not valid_tenant(value):
                raise ValueError("空间 ID 或租户无效")
            if int(key) in mapping or int(key) in global_ids:
                raise ValueError("映射存在重复或冲突空间")
            mapping[int(key)] = value
        return mapping, global_ids
    except (OSError, ValueError, KeyError, TypeError, signing.BadSignature) as exc:
        raise CommandError("无法读取或验证空间映射") from exc
