# Property-Based Tests for Multi-Tenancy Data Isolation

## Overview

This directory contains property-based tests that validate multi-tenancy data isolation across all tenant-scoped database models. These tests use the Hypothesis framework to generate arbitrary test data and verify that the fundamental property of multi-tenancy holds: **queries never return cross-tenant data**.

## Test File

**File**: `test_multi_tenancy_properties.py`

**Framework**: Hypothesis (property-based testing)

**Validates**: Requirements 1.1, 1.2, 20.3 from requirements.md

## Tests Implemented

### 1. `test_user_tenant_isolation`
Tests that user queries respect tenant boundaries.
- Creates 2-4 tenants with 1-3 users each
- Queries users for a specific tenant
- Verifies only users from that tenant are returned

### 2. `test_conversation_tenant_isolation`
Tests that conversation queries respect tenant boundaries.
- Creates conversations with generated phone numbers
- Validates no cross-tenant conversation access

### 3. `test_lead_tenant_isolation`
Tests that lead queries respect tenant boundaries.
- Creates leads with unique phone numbers per tenant
- Ensures leads are properly isolated

### 4. `test_appointment_tenant_isolation`
Tests that appointment queries respect tenant boundaries.
- Creates appointments at different times
- Validates appointment access is tenant-scoped

### 5. `test_knowledge_document_tenant_isolation`
Tests that knowledge base documents respect tenant boundaries.
- Creates 1-3 documents per tenant
- Critical for RAG system to only retrieve tenant-specific knowledge

### 6. `test_vector_embedding_tenant_isolation`
Tests that vector embeddings respect tenant boundaries.
- Creates embeddings with 1536-dimensional vectors
- **Most critical test** - ensures AI retrieval never crosses tenant boundaries
- Validates the RAG system's tenant isolation at the vector level

### 7. `test_cross_model_tenant_consistency`
Tests consistency across related models.
- Creates full relationship chain: User → Conversation → Lead → Appointment
- Validates all related entities share the same tenant_id
- Ensures referential tenant consistency

## Why Property-Based Testing?

Property-based testing is ideal for multi-tenancy validation because:

1. **Specification as code**: Directly tests the property "queries never return cross-tenant data"
2. **Broad coverage**: Automatically tests many different tenant ID combinations
3. **Edge case discovery**: Hypothesis finds corner cases developers might miss
4. **Regression prevention**: Once validated, properties are continuously checked

## Test Configuration

```python
@settings(max_examples=10, deadline=5000)
```

- **max_examples=10**: Each test runs 10 different random scenarios
- **deadline=5000**: Each test has 5 seconds to complete
- **max_examples=8** for vector embedding tests (more complex, needs more time)

## Running the Tests

### Quick Start

```bash
# From the api directory
poetry run pytest tests/integration/test_multi_tenancy_properties.py -v
```

### With Hypothesis Statistics

```bash
# See detailed statistics about what Hypothesis tested
poetry run pytest tests/integration/test_multi_tenancy_properties.py --hypothesis-show-statistics -v
```

### Run Specific Test

```bash
# Test only user isolation
poetry run pytest tests/integration/test_multi_tenancy_properties.py::test_user_tenant_isolation -v

# Test only vector embedding isolation (most critical)
poetry run pytest tests/integration/test_multi_tenancy_properties.py::test_vector_embedding_tenant_isolation -v
```

### Run All Integration Tests

```bash
# Run all integration tests including property tests
poetry run pytest tests/integration/ -v
```

## Expected Output

When all tests pass:

```
tests/integration/test_multi_tenancy_properties.py::test_user_tenant_isolation PASSED        [ 14%]
tests/integration/test_multi_tenancy_properties.py::test_conversation_tenant_isolation PASSED [ 28%]
tests/integration/test_multi_tenancy_properties.py::test_lead_tenant_isolation PASSED        [ 42%]
tests/integration/test_multi_tenancy_properties.py::test_appointment_tenant_isolation PASSED  [ 57%]
tests/integration/test_multi_tenancy_properties.py::test_knowledge_document_tenant_isolation PASSED [ 71%]
tests/integration/test_multi_tenancy_properties.py::test_vector_embedding_tenant_isolation PASSED [ 85%]
tests/integration/test_multi_tenancy_properties.py::test_cross_model_tenant_consistency PASSED [100%]

======================================== 7 passed in 12.34s ========================================
```

## Test Data Strategies

The tests use Hypothesis strategies to generate realistic test data:

### `tenant_data()`
Generates 2-4 arbitrary tenant UUIDs and selects one to query against.

### `phone_number()`
Generates valid US phone numbers in format `+1XXXXXXXXXX`.

### `email_address()`
Generates valid email addresses for user creation.

## Models Tested

All tenant-scoped models are covered:

| Model | Table | Tenant Column | Test Function |
|-------|-------|---------------|---------------|
| User | users | tenant_id | test_user_tenant_isolation |
| Conversation | conversations | tenant_id | test_conversation_tenant_isolation |
| Lead | leads | tenant_id | test_lead_tenant_isolation |
| Appointment | appointments | tenant_id | test_appointment_tenant_isolation |
| KnowledgeDocument | knowledge_documents | tenant_id | test_knowledge_document_tenant_isolation |
| VectorEmbedding | vector_embeddings | tenant_id | test_vector_embedding_tenant_isolation |

## Critical Security Validation

These tests validate the most critical security requirement of the platform:

> **Complete data isolation between businesses (tenants)**

If any of these tests fail, it indicates:
- A query is not properly filtering by tenant_id
- A potential data leak between businesses
- A security vulnerability in the multi-tenancy architecture

## Integration with CI/CD

These tests should be run:
- ✅ Before every commit (pre-commit hook)
- ✅ In CI/CD pipeline before merge
- ✅ Before deployment to any environment
- ✅ After any database schema changes

## Troubleshooting

### Test Failures

If a test fails, it means tenant isolation is broken. Check:
1. All queries include `.where(Model.tenant_id == tenant_id)`
2. Service layer properly extracts tenant_id from JWT
3. No direct database access bypassing tenant filters

### Slow Tests

If tests are slow:
- Reduce `max_examples` for faster feedback (minimum 5)
- Check database connection latency
- Ensure test database is local

### Hypothesis Errors

If Hypothesis reports issues:
- Check the `assume()` statements - they filter out invalid test cases
- Ensure data generation strategies produce valid data
- Review Hypothesis output for clues about what combination failed

## Maintenance

When adding new tenant-scoped models:
1. Add model to imports
2. Create new test function following the pattern
3. Add entry to "Models Tested" table in this README
4. Run tests to verify isolation

## References

- [Hypothesis Documentation](https://hypothesis.readthedocs.io/)
- [Property-Based Testing](https://increment.com/testing/in-praise-of-property-based-testing/)
- Requirements Document: `../../.kiro/specs/platform-architecture/requirements.md`
- Design Document: `../../.kiro/specs/platform-architecture/design.md`
