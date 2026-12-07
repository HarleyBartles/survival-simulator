"""CSRF protection for browser frontends served from arbitrary local ports."""

from ipaddress import ip_address
from urllib.parse import urlsplit

from django.core.exceptions import DisallowedHost
from django.middleware.csrf import CsrfViewMiddleware


def _is_loopback(hostname):
    if not hostname:
        return False
    if hostname.lower().rstrip('.') == 'localhost':
        return True
    try:
        return ip_address(hostname).is_loopback
    except ValueError:
        return False


class LocalPortCsrfViewMiddleware(CsrfViewMiddleware):
    """Trust cross-port origins only when both ends use a loopback hostname."""

    def _origin_verified(self, request):
        if super()._origin_verified(request):
            return True

        origin = request.META.get('HTTP_ORIGIN', '')
        try:
            parsed_origin = urlsplit(origin)
            parsed_origin.port  # Reject malformed ports.
            request_host = urlsplit(f'//{request.get_host()}')
        except (DisallowedHost, ValueError):
            return False

        expected_scheme = 'https' if request.is_secure() else 'http'
        return (
            parsed_origin.scheme == expected_scheme
            and not parsed_origin.username
            and not parsed_origin.password
            and not parsed_origin.path
            and not parsed_origin.query
            and not parsed_origin.fragment
            and _is_loopback(parsed_origin.hostname)
            and _is_loopback(request_host.hostname)
        )
