# Authentication Unit Tests

This directory contains comprehensive unit tests for the authentication system, covering all authentication flows as specified in task 4.4.

## Test Coverage

### Files
- `test_auth_unit.py` - Complete unit tests for authentication flows

### Test Classes

#### 1. TestPasswordHashing
Tests password hashing and verification using bcrypt:
- Password hash generation
- Successful password verification
- Failed password verification
- Salt uniqueness (different hashes for same password)

#### 2. TestJWTTokenCreation
Tests JWT token creation and encoding:
- Access token structure and required fields
- Default token expiration
- Custom token expiration
- Refresh token structure and type marker
- Refresh token 7-day expiration

#### 3. TestJWTTokenDecoding
Tests JWT token decoding and verification:
- Valid access token decoding
- Invalid token signature rejection
- Expired token rejection
- Malformed token handling
- Refresh token verification
- Access token rejection as refresh token
- Invalid refresh token handling

#### 4. TestTenantIDExtraction
Tests tenant_id extraction for multi-tenancy isolation:
- Successful tenant_id extraction from JWT
- Missing tenant_id exception handling
- Invalid tenant_id UUID exception handling

#### 5. TestAuthenticationDependencies
Tests FastAPI authentication dependencies:
- Valid token payload extraction
- Invalid token rejection
- Missing required fields handling

#### 6. TestRegistrationFlow
Tests user registration endpoint and business logic:
- Successful registration (user + business creation)
- JWT token generation with tenant_id
- Duplicate email rejection
- Weak password validation
- Password complexity requirements

#### 7. TestLoginFlow
Tests user login authentication:
- Successful login with correct credentials
- User not found handling
- Incorrect password rejection
- Inactive user account rejection
- JWT token generation with tenant_id binding

#### 8. TestTokenRefreshFlow
Tests token refresh mechanism:
- Successful token refresh with valid refresh token
- Invalid refresh token rejection
- Expired refresh token handling
- User not found during refresh
- Inactive user rejection during refresh
- Access token rejection as refresh token

#### 9. TestMultiTenancyIsolation
Tests tenant_id binding and isolation:
- Unique tenant_id creation per registration
- JWT tokens contain tenant_id
- Different users have different tenant_ids
- Tenant_id extraction preserves isolation

## Requirements Validation

This test suite validates **Requirement 20.1**:
> THE Platform SHALL include unit tests for service layer business logic with minimum 80% code coverage

### Code Coverage Areas:
1. ✅ Password hashing utilities (`app.core.security`)
2. ✅ JWT token creation and verification (`app.core.security`)
3. ✅ Authentication dependencies (`app.core.deps`)
4. ✅ Registration endpoint logic (`app.api.v1.auth.register`)
5. ✅ Login endpoint logic (`app.api.v1.auth.login`)
6. ✅ Token refresh logic (`app.api.v1.auth.refresh_token`)
7. ✅ Tenant_id binding and extraction
8. ✅ Multi-tenancy isolation verification

### Design Requirements Covered:
- **Requirement 8.1**: JWT-based authentication ✅
- **Requirement 8.2**: JWT contains tenant_id ✅
- **Requirement 8.3**: JWT signature verification ✅
- **Requirement 8.4**: Tenant_id extraction and enforcement ✅
- **Requirement 8.6**: Bcrypt password hashing ✅
- **Requirement 1.5**: Session bound to exactly one tenant_id ✅

## Running the Tests

### Prerequisites
1. Poetry installed
2. Python 3.11+
3. All dependencies installed

### Commands

Run all authentication unit tests:
```bash
cd apps/api
poetry run pytest tests/unit/test_auth_unit.py -v
```

Run with coverage report:
```bash
poetry run pytest tests/unit/test_auth_unit.py --cov=app.core.security --cov=app.core.deps --cov=app.api.v1.auth --cov-report=html --cov-report=term
```

Run specific test class:
```bash
poetry run pytest tests/unit/test_auth_unit.py::TestLoginFlow -v
```

Run specific test:
```bash
poetry run pytest tests/unit/test_auth_unit.py::TestLoginFlow::test_successful_login -v
```

Run with detailed output:
```bash
poetry run pytest tests/unit/test_auth_unit.py -vv --tb=long
```

### Expected Results

All tests should pass with the following summary:
- **Total tests**: 45+
- **Test classes**: 9
- **Coverage**: 80%+ for authentication modules

## Test Characteristics

### Unit Test Best Practices Applied:
1. **Isolated**: Each test is independent and doesn't rely on external state
2. **Fast**: All tests use mocks, no database or network calls
3. **Focused**: Each test verifies a single behavior
4. **Readable**: Clear test names describing what is being tested
5. **Maintainable**: Uses fixtures and mocks to reduce duplication

### Mocking Strategy:
- Database sessions are mocked with `AsyncMock`
- Database query results are mocked with `Mock` objects
- User and Business models are mocked to avoid database dependencies
- All tests run in-memory with no external dependencies

### Test Data:
- Uses real UUIDs via `uuid.uuid4()`
- Uses real password hashing via bcrypt
- Uses real JWT encoding/decoding via python-jose
- Mock objects simulate database behavior

## Integration with CI/CD

These tests are designed to run in CI/CD pipelines:
- No external dependencies required
- Fast execution (< 5 seconds)
- Clear pass/fail indicators
- Detailed error messages on failure

Add to GitHub Actions:
```yaml
- name: Run authentication unit tests
  run: |
    cd apps/api
    poetry install
    poetry run pytest tests/unit/test_auth_unit.py -v --cov
```

## Future Enhancements

Potential additions to the test suite:
1. Rate limiting tests
2. Token blacklist/revocation tests
3. Role-based access control tests
4. OAuth2 flow tests (when implemented)
5. Security header validation tests
6. Session management tests

## Troubleshooting

### Common Issues:

**Import errors:**
```bash
# Ensure you're in the correct directory
cd apps/api
# Ensure dependencies are installed
poetry install
```

**Async test errors:**
```bash
# Ensure pytest-asyncio is installed
poetry add --dev pytest-asyncio
# Verify pytest.ini has asyncio_mode = "auto"
```

**Mock errors:**
```bash
# Ensure you're using unittest.mock correctly
from unittest.mock import Mock, AsyncMock, patch
```

## Contact

For questions or issues with these tests, refer to:
- Task 4.4 in `tasks.md`
- Requirements 20.1 in `requirements.md`
- Authentication design in `design.md`
