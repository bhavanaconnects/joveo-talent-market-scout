"""Start the web app: ``python -m scout.web``. Settings come from the environment / .env."""
import uvicorn

from scout.config import get_settings
from scout.web.api import bind_problem, create_app


def main() -> None:
    settings = get_settings()
    token = settings.access_token.get_secret_value()
    problem = bind_problem(settings.web_host, token)
    if problem:
        raise SystemExit(problem)
    app = create_app(access_token=token, allowed_hosts=settings.allowed_host_list)
    # forwarded_allow_ips: hosting platforms terminate HTTPS in front of the app.
    uvicorn.run(app, host=settings.web_host, port=settings.port, proxy_headers=True, forwarded_allow_ips="*")


if __name__ == "__main__":
    main()
