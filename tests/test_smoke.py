from fastapi.testclient import TestClient

from app import app


def test_app_has_health_route():
    response = TestClient(app).get("/health")
    assert response.status_code == 200 and response.json()["status"] == "ok"


def test_http_client_loggers_do_not_log_request_urls():
    import logging

    import config.logging_config as logging_config

    logging_config._configured = False
    logging_config.get_logger("x")
    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING
