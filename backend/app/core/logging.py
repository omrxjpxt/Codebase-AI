import logging
import json
import uuid
from datetime import datetime
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from contextvars import ContextVar

from app.core.credential_crypto import redact_secrets_from_text

request_id_ctx_var: ContextVar[str] = ContextVar("request_id", default=None)

class JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        raw_message = record.getMessage()
        sanitized_message = redact_secrets_from_text(raw_message)

        log_obj = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": record.levelname,
            "logger": record.name,
            "message": sanitized_message,
        }
        
        req_id = request_id_ctx_var.get()
        if req_id:
            log_obj["request_id"] = req_id
            
        if record.exc_info:
            formatted_exc = self.formatException(record.exc_info)
            log_obj["exception"] = redact_secrets_from_text(formatted_exc)
            
        return json.dumps(log_obj)


def setup_logging():
    handler = logging.StreamHandler()
    handler.setFormatter(JSONFormatter())
    
    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.handlers = [handler]
    
    # Configure specific loggers if needed
    logging.getLogger("uvicorn.access").handlers = [handler]
    logging.getLogger("uvicorn.error").handlers = [handler]

class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        incoming_req_id = request.headers.get("x-request-id")
        if incoming_req_id and len(incoming_req_id.strip()) <= 128:
            req_id = incoming_req_id.strip()
        else:
            req_id = str(uuid.uuid4())

        request_id_ctx_var.set(req_id)
        request.state.request_id = req_id
        
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        return response
