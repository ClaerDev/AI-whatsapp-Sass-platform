"""Unit tests for standardized error response handling.

Tests cover:
- ErrorResponse schema structure and validation
- Custom exception class hierarchy and attributes
- Global exception handler behaviour via TestClient
- HTTP status code mapping from exceptions to responses
- Validation error formatting (per-field details)

Requirements: 9.4
"""

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.schemas.errors import ErrorResponse, ValidationErrorDetail
from app.core.exceptions import (
    AppBaseException,
    BadRequestError,
    BusinessNotFoundError,
    ConversationNotFoundError,
    DuplicateResourceError,
    ExternalServiceError,
    ForbiddenError,
    InsufficientRoleError,
    InternalError,
    InvalidCredentialsError,
    InvalidTokenError,
    LeadNotFoundError,
    AppointmentNotFoundError,
    DocumentNotFoundError,
    NotFoundError,
    RateLimitError,
    ServiceUnavailableError,
    TenantMismatchError,
    TokenExpiredError,
    UnauthorizedError,
    UnprocessableError,
    ValidationError as AppValidationError,
    ConflictError,
)


# ---------------------------------------------------------------------------
# Schema tests
# ---------------------------------------------------------------------------


class TestErrorResponseSchema:
    def test_required_fields_present(self):
        err = ErrorResponse(
            status_code=404,
            error_code="not_found",
            message="Resource not found",
        )
        assert err.status_code == 404
        assert err.error_code == "not_found"
        assert err.message == "Resource not found"
        assert err.details is None

    def test_optional_details_can_be_set(self):
        err = ErrorResponse(
            status_code=422,
            error_code="validation_error",
            message="Validation failed",
            details=[{"field": "email", "message": "invalid email"}],
        )
        assert err.details is not None
        assert err.details[0]["field"] == "email"

    def test_details_accepts_any_type(self):
        # details can be a dict, list, string, or None
        for details in [None, "extra info", {"key": "value"}, [1, 2, 3]]:
            err = ErrorResponse(
                status_code=400, error_code="bad_request", message="Bad", details=details
            )
            assert err.details == details

    def test_schema_serialisation(self):
        err = ErrorResponse(
            status_code=401,
            error_code="unauthorized",
            message="Not authenticated",
        )
        data = err.model_dump()
        assert set(data.keys()) == {"status_code", "error_code", "message", "details"}


class TestValidationErrorDetailSchema:
    def test_required_fields(self):
        detail = ValidationErrorDetail(field="body.email", message="invalid email")
        assert detail.field == "body.email"
        assert detail.message == "invalid email"
        assert detail.invalid_value is None

    def test_invalid_value_optional(self):
        detail = ValidationErrorDetail(
            field="body.age", message="too small", invalid_value=-1
        )
        assert detail.invalid_value == -1


# ---------------------------------------------------------------------------
# Exception class tests
# ---------------------------------------------------------------------------


class TestCustomExceptions:
    """Verify every exception carries the correct status_code and error_code."""

    @pytest.mark.parametrize(
        "exc_class, expected_status, expected_code",
        [
            (BadRequestError, 400, "bad_request"),
            (AppValidationError, 400, "validation_error"),
            (DuplicateResourceError, 409, "duplicate_resource"),
            (UnauthorizedError, 401, "unauthorized"),
            (InvalidCredentialsError, 401, "invalid_credentials"),
            (TokenExpiredError, 401, "token_expired"),
            (InvalidTokenError, 401, "invalid_token"),
            (ForbiddenError, 403, "forbidden"),
            (TenantMismatchError, 403, "tenant_mismatch"),
            (InsufficientRoleError, 403, "insufficient_role"),
            (NotFoundError, 404, "not_found"),
            (BusinessNotFoundError, 404, "business_not_found"),
            (ConversationNotFoundError, 404, "conversation_not_found"),
            (LeadNotFoundError, 404, "lead_not_found"),
            (AppointmentNotFoundError, 404, "appointment_not_found"),
            (DocumentNotFoundError, 404, "document_not_found"),
            (ConflictError, 409, "conflict"),
            (UnprocessableError, 422, "unprocessable_entity"),
            (RateLimitError, 429, "rate_limit_exceeded"),
            (InternalError, 500, "internal_error"),
            (ExternalServiceError, 502, "external_service_error"),
            (ServiceUnavailableError, 503, "service_unavailable"),
        ],
    )
    def test_status_and_error_code(self, exc_class, expected_status, expected_code):
        exc = exc_class()
        assert exc.status_code == expected_status
        assert exc.error_code == expected_code

    def test_custom_message_is_stored(self):
        exc = NotFoundError("Conversation with id 123 not found")
        assert exc.message == "Conversation with id 123 not found"
        assert str(exc) == "Conversation with id 123 not found"

    def test_details_stored(self):
        exc = BadRequestError("Invalid input", details={"field": "phone"})
        assert exc.details == {"field": "phone"}

    def test_defaults_when_no_args(self):
        exc = NotFoundError()
        assert exc.message == "Resource not found"
        assert exc.details is None

    def test_is_subclass_of_base(self):
        for cls in [
            NotFoundError,
            UnauthorizedError,
            TenantMismatchError,
            BusinessNotFoundError,
        ]:
            assert issubclass(cls, AppBaseException)
            assert issubclass(cls, Exception)


# ---------------------------------------------------------------------------
# Global exception handler integration tests
# ---------------------------------------------------------------------------


def _build_test_app() -> FastAPI:
    """Build a minimal FastAPI app with the handlers registered (same as main.py)."""
    from fastapi import FastAPI, status
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse
    from pydantic import BaseModel
    from starlette.exceptions import HTTPException as StarletteHTTPException

    # Re-import the helper from main so handlers are identical
    from app.main import (
        app_exception_handler,
        http_exception_handler,
        validation_exception_handler,
        generic_exception_handler,
    )

    test_app = FastAPI()
    test_app.add_exception_handler(AppBaseException, app_exception_handler)  # type: ignore[arg-type]
    test_app.add_exception_handler(StarletteHTTPException, http_exception_handler)  # type: ignore[arg-type]
    test_app.add_exception_handler(RequestValidationError, validation_exception_handler)  # type: ignore[arg-type]
    test_app.add_exception_handler(Exception, generic_exception_handler)

    class Item(BaseModel):
        email: str
        age: int

    @test_app.get("/raise-not-found")
    async def raise_not_found():
        raise NotFoundError("Widget not found")

    @test_app.get("/raise-tenant-mismatch")
    async def raise_tenant_mismatch():
        raise TenantMismatchError()

    @test_app.get("/raise-unauthorized")
    async def raise_unauthorized():
        raise UnauthorizedError("Token missing")

    @test_app.get("/raise-http-404")
    async def raise_http_404():
        raise HTTPException(status_code=404, detail="Not found via HTTPException")

    @test_app.get("/raise-http-401")
    async def raise_http_401():
        raise HTTPException(status_code=401, detail="Unauthorized via HTTPException")

    @test_app.get("/raise-http-403")
    async def raise_http_403():
        raise HTTPException(status_code=403, detail="Forbidden via HTTPException")

    @test_app.get("/raise-http-500")
    async def raise_http_500():
        raise HTTPException(status_code=500, detail="Internal server error")

    @test_app.get("/raise-generic")
    async def raise_generic():
        raise RuntimeError("Unexpected boom")

    @test_app.post("/validate-item")
    async def validate_item(item: Item):
        return item

    return test_app


@pytest.fixture(scope="module")
def test_client():
    return TestClient(_build_test_app(), raise_server_exceptions=False)


class TestAppExceptionHandler:
    def test_not_found_returns_404(self, test_client):
        resp = test_client.get("/raise-not-found")
        assert resp.status_code == 404
        body = resp.json()
        assert body["status_code"] == 404
        assert body["error_code"] == "not_found"
        assert "Widget not found" in body["message"]
        assert body["details"] is None

    def test_tenant_mismatch_returns_403(self, test_client):
        resp = test_client.get("/raise-tenant-mismatch")
        assert resp.status_code == 403
        body = resp.json()
        assert body["error_code"] == "tenant_mismatch"

    def test_unauthorized_returns_401(self, test_client):
        resp = test_client.get("/raise-unauthorized")
        assert resp.status_code == 401
        body = resp.json()
        assert body["error_code"] == "unauthorized"
        assert body["message"] == "Token missing"

    def test_response_contains_all_fields(self, test_client):
        resp = test_client.get("/raise-not-found")
        body = resp.json()
        assert "status_code" in body
        assert "error_code" in body
        assert "message" in body
        assert "details" in body


class TestHttpExceptionHandler:
    def test_http_404_uses_not_found_code(self, test_client):
        resp = test_client.get("/raise-http-404")
        assert resp.status_code == 404
        body = resp.json()
        assert body["error_code"] == "not_found"
        assert body["message"] == "Not found via HTTPException"

    def test_http_401_uses_unauthorized_code(self, test_client):
        resp = test_client.get("/raise-http-401")
        assert resp.status_code == 401
        body = resp.json()
        assert body["error_code"] == "unauthorized"

    def test_http_403_uses_forbidden_code(self, test_client):
        resp = test_client.get("/raise-http-403")
        assert resp.status_code == 403
        body = resp.json()
        assert body["error_code"] == "forbidden"

    def test_http_500_uses_internal_error_code(self, test_client):
        resp = test_client.get("/raise-http-500")
        assert resp.status_code == 500
        body = resp.json()
        assert body["error_code"] == "internal_error"

    def test_consistent_envelope_shape(self, test_client):
        resp = test_client.get("/raise-http-404")
        body = resp.json()
        assert set(body.keys()) == {"status_code", "error_code", "message", "details"}


class TestValidationExceptionHandler:
    def test_invalid_body_returns_422(self, test_client):
        resp = test_client.post("/validate-item", json={"email": "not-an-email", "age": "oops"})
        assert resp.status_code == 422
        body = resp.json()
        assert body["error_code"] == "validation_error"
        assert body["message"] == "Request validation failed"

    def test_validation_details_list_present(self, test_client):
        resp = test_client.post("/validate-item", json={"email": "not-an-email", "age": "oops"})
        body = resp.json()
        assert isinstance(body["details"], list)
        assert len(body["details"]) > 0

    def test_validation_detail_has_field_and_message(self, test_client):
        resp = test_client.post("/validate-item", json={})
        body = resp.json()
        fields = [d["field"] for d in body["details"]]
        # Both 'email' and 'age' are required
        assert any("email" in f for f in fields)
        assert any("age" in f for f in fields)

    def test_missing_body_returns_422(self, test_client):
        resp = test_client.post("/validate-item")
        assert resp.status_code == 422
        body = resp.json()
        assert body["error_code"] == "validation_error"


class TestGenericExceptionHandler:
    def test_unhandled_exception_returns_500(self, test_client):
        resp = test_client.get("/raise-generic")
        assert resp.status_code == 500
        body = resp.json()
        assert body["error_code"] == "internal_error"
        assert body["status_code"] == 500

    def test_generic_500_does_not_leak_internals(self, test_client):
        resp = test_client.get("/raise-generic")
        body = resp.json()
        # The runtime error message should NOT be in the response
        assert "Unexpected boom" not in body.get("message", "")
