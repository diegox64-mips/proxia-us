from urllib.parse import urlsplit


def build_netiv_api_url(base_url, endpoint):
    parts = urlsplit(base_url.strip())
    base_path = parts.path.rstrip('/').removesuffix('/api')
    return parts._replace(path=f"{base_path}/api/{endpoint.lstrip('/')}").geturl()
