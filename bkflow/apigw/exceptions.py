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

from django.utils.translation import gettext_lazy as _

from bkflow.exceptions import BKFLOWException


class GatewayResourceNotFound(Exception):
    """全租户网关资源不存在或不可见，对外不区分拒绝原因。"""


class CreateTokenException(BKFLOWException):
    CODE = None
    MESSAGE = _("创建Token失败")
    STATUS_CODE = 500


class CreateTemplateException(BKFLOWException):
    CODE = None
    MESSAGE = _("创建模板失败")
    STATUS_CODE = 500


class UpdateTemplateException(BKFLOWException):
    CODE = None
    MESSAGE = _("模板更新失败")
    STATUS_CODE = 500


class PaginateParamsException(BKFLOWException):
    CODE = None
    MESSAGE = _("分页参数校验失败")
    STATUS_CODE = 500


class GatewayExpressionException(BKFLOWException):
    CODE = None
    MESSAGE = _("网关表达式校验失败")
    STATUS_CODE = 500
