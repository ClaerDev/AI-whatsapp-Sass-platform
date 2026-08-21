# Task 2.4 - Property-Based Tests for Multi-Tenancy Data Isolation

## Summary

Created comprehensive property-based tests using Hypothesis to verify multi-tenancy data isolation across all tenant-scoped models in the platform.

## Files Created

- `tests/test_multi_tenancy_isolation.py` - Complete property-based test suite

## Test Coverage

### Property 1: Tenant Isolation in Queries
**Validates: Requirements 1.1, 1.2, 20.3**

The test suite includes property-based tests for all tenant-scoped models:

1. **Business Isolation** (`test_business_isolation_not_cross_contaminated`)
   - Verifies businesses with different IDs are completely isolated
   - Generates arbitrary business names using Hypothesis

2. **User Tenant Isolation** (`test_user_tenant_isolation`)
   - Verifies users are isolated by tenant_id
   - Generates arbitrary emails and names
   - Ensures querying by one tenant never returns users from another

3. **Conversation Tenant Isolation** (`test_conversation_tenant_isolation`)
   - Verifies conversations are isolated by tenant_id
   - Generates arbitrary phone numbers and customer names
   - Tests cross-tenant conversation leakage prevention

4. **Message Tenant Isolation** (`test_message_tenant_isolation_via_conversation`)
   - Verifies messages are isolated through conversation tenant relationships
   - Tests that querying messages via conversation tenant filtering never returns cross-tenant data
   - Generates arbitrary message content

5. **Lead Tenant Isolation** (`test_lead_tenant_isolation`)
   - Verifies leads are isolated by tenant_id
   - Generates arbitrary phone numbers and emails
   - Ensures tenant-specific lead queries never cross boundaries

6. **Appointment Tenant Isolation** (`test_appointment_tenant_isolation`)
   - Verifies appointments are isolated by tenant_id
   - Generates arbitrary customer information and appointment times
   - Tests tenant filtering for scheduled events

7. **Knowledge Document Tenant Isolation** (`test_knowledge_document_tenant_isolation`)
   - Verifies knowledge documents are isolated by tenant_id
   - Generates arbitrary document titles and content
   - Tests RAG knowledge base tenant separation

8. **Vector Embedding Tenant Isolation** (`test_vector_embedding_tenant_isolation`)
   - Verifies vector embeddings are isolated by tenant_id
   - Generates arbitrary chunk text
   - Tests that similarity searches respect tenant boundaries

9. **Multi-Tenant Complete Isolation** (`test_multi_tenant_complete_isolation`)
   - Integration test verifying complete isolation across multiple tenants (3 tenants)
   - Tests conversations and leads simultaneously
   - Ensures querying one tenant never returns data from any other tenant

## Test Implementation Details

### Custom Hypothesis Strategies

The tests use custom Hypothesis strategies for generating valid test data:

- `tenant_id_strategy()` - Generates valid UUIDs for tenant IDs
- `phone_number_strategy()` - Generates valid 10-digit phone numbers
- `email_strategy()` - Generates valid email addresses
- `business_name_strategy()` - Generates business names with valid characters
- `customer_name_strategy()` - Generates customer names
- `message_content_strategy()` - Generates message content
- `chunk_text_strategy()` - Generates document chunk text

### Test Configuration

- **Max Examples**: Set to 15-20 per test for reasonable execution time
- **Deadline**: Disabled to allow for async database operations
- **Health Checks**: Function-scoped fixture health check suppressed for async compatibility

### Async Support

All tests are properly marked with:
- `@pytest.mark.asyncio` for async execution
- Use of `AsyncSession` for database operations
- Proper cleanup through transaction rollback in conftest fixtures

## Property Being Tested

**Core Property**: For any arbitrary tenant_id and test data, queries filtered by one tenant_id should NEVER return data belonging to a different tenant_id.

This property is tested across:
- Direct tenant relationships (businesses, users, conversations, leads, appointments, knowledge_documents, vector_embeddings)
- Indirect relationships (messages through conversations)
- Multiple simultaneous tenants (3-tenant integration test)

## Running the Tests

To run these property-based tests:

```bash
# From apps/api directory
poetry run pytest tests/test_multi_tenancy_isolation.py -v

# Run with more examples for thorough testing
poetry run pytest tests/test_multi_tenancy_isolation.py -v --hypothesis-show-statistics

# Run specific test
poetry run pytest tests/test_multi_tenancy_isolation.py::TestMultiTenancyDataIsolation::test_conversation_tenant_isolation -v
```

## Expected Behavior

All tests should PASS, confirming:
1. Multi-tenancy data isolation is properly enforced at the database query level
2. Foreign key relationships maintain tenant boundaries
3. No data leakage occurs between tenants across any model
4. The isolation holds for arbitrary tenant IDs and test data

## Notes

- These tests use Hypothesis for property-based testing as specified in Requirements 20.3 and 20.5
- The tests verify Requirements 1.1 (row-level tenant isolation) and 1.2 (tenant_id in all queries)
- All tenant-scoped models from the design are covered
- Tests use database transactions that are rolled back after each test for isolation
- The conftest.py fixture provides proper async database session management

## Integration with CI/CD

These tests should be:
1. Run as part of the integration test suite
2. Executed before any deployment
3. Used to verify multi-tenancy isolation remains intact after schema changes
4. Monitored for any failures indicating tenant isolation breaches
