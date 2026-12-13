"""Start the web app: ``python -m scout.web``. Settings come from the environment / .env."""
import uvicorn

from scout.config import get_settings
from scout.web.api import create_app


def main() -> None:
    settings = get_settings()
    app = create_app(access_token=None, allowed_hosts=settings.allowed_host_list)
    # forwarded_allow_ips: hosting platforms terminate HTTPS in front of the app.
    uvicorn.run(app, host=settings.web_host, port=settings.port, proxy_headers=True, forwarded_allow_ips="*")


if __name__ == "__main__":
    main()
