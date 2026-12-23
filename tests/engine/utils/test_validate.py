"""Test validate utils"""

from unittest import mock

from bkflow.utils.validate import (
    DomainValidator,
    OutboundCallbackValidator,
    get_top_level_domain,
    host_resolves_to_safe_ips,
)


class TestValidateUtils:
    """Test domain validation utilities"""

    def test_domain_validation(self):
        """Test domain validation"""
        # Get top level domain
        assert get_top_level_domain("http://example.com") == "example.com"
        assert get_top_level_domain("https://sub.example.com") == "example.com"

        # Check disabled
        with mock.patch("bkflow.utils.validate.settings") as mock_settings:
            mock_settings.ENABLE_HTTP_PLUGIN_DOMAINS_CHECK = False
            is_valid, err = DomainValidator.validate("http://any-domain.com")
            assert is_valid is True

        # Default allowed domain
        with mock.patch("bkflow.utils.validate.settings") as mock_settings, mock.patch(
            "bkflow.utils.validate.host_resolves_to_safe_ips", return_value=True
        ):
            mock_settings.ENABLE_HTTP_PLUGIN_DOMAINS_CHECK = True
            mock_settings.ALLOWED_HTTP_PLUGIN_DOMAINS = None
            mock_settings.BK_URL = "http://bk.example.com"
            is_valid, err = DomainValidator.validate("http://api.bk.example.com")
            assert is_valid is True

        # Custom allowed domains
        with mock.patch("bkflow.utils.validate.settings") as mock_settings, mock.patch(
            "bkflow.utils.validate.host_resolves_to_safe_ips", return_value=True
        ):
            mock_settings.ENABLE_HTTP_PLUGIN_DOMAINS_CHECK = True
            mock_settings.ALLOWED_HTTP_PLUGIN_DOMAINS = "example.com,test.com"
            assert DomainValidator.validate("http://sub.example.com")[0] is True
            is_valid, err = DomainValidator.validate("http://other.com")
            assert is_valid is False
            assert "example.com" in err

        # Not allowed
        with mock.patch("bkflow.utils.validate.settings") as mock_settings:
            mock_settings.ENABLE_HTTP_PLUGIN_DOMAINS_CHECK = True
            mock_settings.ALLOWED_HTTP_PLUGIN_DOMAINS = "allowed.com"
            is_valid, err = DomainValidator.validate("http://forbidden.com")
            assert is_valid is False

    def test_unsafe_ip_and_userinfo_are_rejected(self):
        """私网/回环/链路本地地址和 userinfo 形式必须被拒绝。"""
        assert host_resolves_to_safe_ips("127.0.0.1") is False
        assert host_resolves_to_safe_ips("169.254.169.254") is False
        assert host_resolves_to_safe_ips("10.0.0.1") is False

        with mock.patch("bkflow.utils.validate.settings") as mock_settings:
            mock_settings.ENABLE_OUTBOUND_CALLBACK_DOMAINS_CHECK = True
            mock_settings.ALLOWED_OUTBOUND_CALLBACK_DOMAINS = "bk.example.com"
            mock_settings.ALLOW_OUTBOUND_CALLBACK_PRIVATE_IP = False
            mock_settings.BK_URL = "http://bk.example.com"

            assert OutboundCallbackValidator.validate("http://bk.example.com@evil.com/hook")[0] is False
            assert OutboundCallbackValidator.validate("http://127.0.0.1/hook")[0] is False

    def test_outbound_callback_allows_configured_public_domain(self):
        """配置域名解析到公网地址时允许回调。"""
        with mock.patch("bkflow.utils.validate.settings") as mock_settings, mock.patch(
            "bkflow.utils.validate.host_resolves_to_safe_ips", return_value=True
        ):
            mock_settings.ENABLE_OUTBOUND_CALLBACK_DOMAINS_CHECK = True
            mock_settings.ALLOWED_OUTBOUND_CALLBACK_DOMAINS = "example.com"
            mock_settings.ALLOW_OUTBOUND_CALLBACK_PRIVATE_IP = False
            mock_settings.BK_URL = "http://bk.example.com"

            assert OutboundCallbackValidator.validate("https://api.example.com/hook")[0] is True
