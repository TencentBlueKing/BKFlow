"""
Tencent is pleased to support the open source community by making 蓝鲸智云PaaS平台社区版 (BlueKing PaaS Community
Edition) available.
Copyright (C) 2017 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (the "License"); you may not use this file except in compliance with the License.
You may obtain a copy of the License at
http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on
an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the
specific language governing permissions and limitations under the License.
"""

import ipaddress
import logging
import socket
from urllib.parse import urlparse

import tldextract
from django.conf import settings

logger = logging.getLogger("root")

HTTP_PLUGIN_ALLOWED_SCHEMES = {"http", "https"}
UNSAFE_IP_ATTRS = ("is_private", "is_loopback", "is_link_local", "is_multicast", "is_reserved", "is_unspecified")
# 允许内网地址时仍然拒绝本机、链路本地（含云厂商元数据地址）等目标
ALWAYS_UNSAFE_IP_ATTRS = ("is_loopback", "is_link_local", "is_multicast", "is_reserved", "is_unspecified")


def get_url_hostname(url):
    """提取 URL 主机名；拒绝非 HTTP(S)、userinfo 和空主机。"""
    if not url:
        return ""
    try:
        parsed = urlparse(url)
    except (TypeError, ValueError):
        return ""
    if parsed.scheme.lower() not in HTTP_PLUGIN_ALLOWED_SCHEMES:
        return ""
    if parsed.username or parsed.password:
        return ""
    return (parsed.hostname or "").strip().strip(".").lower()


def get_top_level_domain(url):
    """兼容旧调用：返回可注册的一级域名。"""
    hostname = get_url_hostname(url) if "://" in str(url) else str(url).strip().strip(".").lower()
    extracted = tldextract.extract(hostname)
    return "{}.{}".format(extracted.domain, extracted.suffix)


def normalize_domain(domain):
    return (domain or "").strip().strip(".").lower()


def host_match_allowed_domains(hostname, allowed_domains):
    hostname = normalize_domain(hostname)
    if not hostname:
        return False
    for allowed_domain in allowed_domains or []:
        allowed_domain = normalize_domain(allowed_domain)
        if not allowed_domain:
            continue
        if hostname == allowed_domain or hostname.endswith("." + allowed_domain):
            return True
    return False


def parse_ip_address(hostname):
    try:
        return ipaddress.ip_address(hostname)
    except (TypeError, ValueError):
        return None


def resolve_host_ips(hostname):
    """解析主机全部 IP；解析失败返回空列表，由调用方拒绝。"""
    try:
        infos = socket.getaddrinfo(hostname, None)
    except (socket.gaierror, UnicodeError, OSError):
        return []
    ips = set()
    for info in infos:
        address = info[4][0]
        ip = parse_ip_address(address)
        if ip is not None:
            ips.add(ip)
    return list(ips)


def is_safe_ip_address(ip, allow_private=False):
    if getattr(ip, "ipv4_mapped", None):
        return is_safe_ip_address(ip.ipv4_mapped, allow_private)
    unsafe_attrs = ALWAYS_UNSAFE_IP_ATTRS if allow_private else UNSAFE_IP_ATTRS
    for attr in unsafe_attrs:
        if getattr(ip, attr):
            return False
    return True


def host_resolves_to_safe_ips(hostname, allow_private=False):
    ip = parse_ip_address(hostname)
    if ip is not None:
        return is_safe_ip_address(ip, allow_private)
    ips = resolve_host_ips(hostname)
    if not ips:
        return False
    return all(is_safe_ip_address(ip, allow_private) for ip in ips)


def split_domains(domains):
    if not domains:
        return []
    if isinstance(domains, str):
        domains = domains.split(",")
    return [normalize_domain(domain) for domain in domains if domain and domain.strip()]


def validate_url_with_domains(url, allowed_domains, allow_private=False):
    hostname = get_url_hostname(url)
    if not hostname:
        return False, allowed_domains
    if not host_match_allowed_domains(hostname, allowed_domains):
        return False, allowed_domains
    if not host_resolves_to_safe_ips(hostname, allow_private):
        return False, allowed_domains
    return True, []


class DomainValidator:
    """HTTP 插件域名校验。"""

    @staticmethod
    def validate(url):
        """
        return is_valid(bool), allowed_domains(list)
        """
        if not settings.ENABLE_HTTP_PLUGIN_DOMAINS_CHECK:
            return True, []

        if not settings.ALLOWED_HTTP_PLUGIN_DOMAINS:
            # 默认只允许访问蓝鲸域名
            allowed_domains = [get_top_level_domain(settings.BK_URL)]
        else:
            allowed_domains = split_domains(settings.ALLOWED_HTTP_PLUGIN_DOMAINS)

        return validate_url_with_domains(
            url,
            allowed_domains,
            allow_private=getattr(settings, "ALLOW_HTTP_PLUGIN_PRIVATE_IP", False),
        )


class OutboundCallbackValidator:
    """服务端主动发起回调、Webhook 等出站请求的地址校验。

    与 HTTP 插件白名单分开配置，避免为放行回调地址而放宽插件访问范围。
    默认只允许蓝鲸域名，并拒绝回环、私网、链路本地和云元数据地址。
    """

    @staticmethod
    def validate(url, extra_allowed_domains=None):
        if not getattr(settings, "ENABLE_OUTBOUND_CALLBACK_DOMAINS_CHECK", True):
            return True, []

        allowed_domains = split_domains(getattr(settings, "ALLOWED_OUTBOUND_CALLBACK_DOMAINS", ""))
        if not allowed_domains:
            allowed_domains = [get_top_level_domain(settings.BK_URL)]
        allowed_domains.extend(split_domains(extra_allowed_domains))

        return validate_url_with_domains(
            url,
            allowed_domains,
            allow_private=getattr(settings, "ALLOW_OUTBOUND_CALLBACK_PRIVATE_IP", False),
        )
