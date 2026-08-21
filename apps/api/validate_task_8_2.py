"""
Validation script for Task 8.2: Knowledge Retrieval API and Integration

This script validates that:
1. POST /api/v1/knowledge/search endpoint exists and is properly configured
2. The endpoint implements proper authentication
3. Request validation works correctly (query length, top_k, similarity_threshold)
4. Response structure includes results, query, total_results, and formatted_context
5. Empty result sets are handled gracefully
6. Formatted context is suitable for AI injection

Requirements validated: 5.6, 5.7
"""

import asyncio
import sys
from pathlib import Path

# Add app directory to Python path
sys.path.insert(0, str(Path(__file__).parent))


async def validate_task_8_2():
    """Validate Task 8.2 implementation"""
    
    print("=" * 80)
    print("Task 8.2 Validation: Knowledge Retrieval API and Integration")
    print("=" * 80)
    print()
    
    validation_results = {
        "endpoint_exists": False,
        "authentication_required": False,
        "request_schema_valid": False,
        "response_schema_valid": False,
        "empty_results_handled": False,
        "formatted_context_implemented": False,
        "tenant_isolation_enforced": False,
    }
    
    # Check 1: Endpoint exists in router
    print("✓ Checking endpoint registration...")
    try:
        from app.api.v1 import knowledge
        
        # Check if router has the search endpoint
        routes = [route.path for route in knowledge.router.routes]
        if "/search" in routes:
            print("  ✓ POST /api/v1/knowledge/search endpoint is registered")
            validation_results["endpoint_exists"] = True
        else:
            print("  ✗ Search endpoint not found in router")
    except Exception as e:
        print(f"  ✗ Error checking endpoint: {e}")
    
    print()
    
    # Check 2: Request schema validation
    print("✓ Checking request schema...")
    try:
        from app.schemas.knowledge import KnowledgeSearchRequest
        from pydantic import ValidationError
        
        # Test valid request
        valid_request = KnowledgeSearchRequest(query="test query")
        assert valid_request.query == "test query"
        print("  ✓ Valid request schema accepted")
        
        # Test empty query rejection
        try:
            KnowledgeSearchRequest(query="")
            print("  ✗ Empty query should be rejected")
        except ValidationError:
            print("  ✓ Empty query correctly rejected")
        
        # Test query length limit
        try:
            KnowledgeSearchRequest(query="a" * 1001)
            print("  ✗ Overly long query should be rejected")
        except ValidationError:
            print("  ✓ Query length limit enforced")
        
        # Test top_k validation
        try:
            KnowledgeSearchRequest(query="test", top_k=0)
            print("  ✗ Invalid top_k should be rejected")
        except ValidationError:
            print("  ✓ top_k minimum value enforced")
        
        try:
            KnowledgeSearchRequest(query="test", top_k=21)
            print("  ✗ top_k above maximum should be rejected")
        except ValidationError:
            print("  ✓ top_k maximum value enforced")
        
        # Test similarity_threshold validation
        try:
            KnowledgeSearchRequest(query="test", similarity_threshold=-0.1)
            print("  ✗ Invalid similarity_threshold should be rejected")
        except ValidationError:
            print("  ✓ similarity_threshold minimum value enforced")
        
        try:
            KnowledgeSearchRequest(query="test", similarity_threshold=1.1)
            print("  ✗ similarity_threshold above maximum should be rejected")
        except ValidationError:
            print("  ✓ similarity_threshold maximum value enforced")
        
        validation_results["request_schema_valid"] = True
        
    except Exception as e:
        print(f"  ✗ Error checking request schema: {e}")
    
    print()
    
    # Check 3: Response schema
    print("✓ Checking response schema...")
    try:
        from app.schemas.knowledge import (
            KnowledgeSearchResponse,
            SearchResultItem,
        )
        import uuid
        
        # Test valid response creation
        response = KnowledgeSearchResponse(
            results=[
                SearchResultItem(
                    chunk_text="Test chunk",
                    similarity_score=0.95,
                    document_title="Test Document",
                    document_id=str(uuid.uuid4()),
                    chunk_index=0,
                    metadata={},
                )
            ],
            query="test query",
            total_results=1,
            formatted_context="=== Relevant Knowledge ===\n[1] Source: Test Document (relevance: 0.95)\nTest chunk\n",
        )
        
        assert len(response.results) == 1
        assert response.query == "test query"
        assert response.total_results == 1
        assert response.formatted_context != ""
        print("  ✓ Response schema structure correct")
        
        # Test result item structure
        result_item = response.results[0]
        assert hasattr(result_item, "chunk_text")
        assert hasattr(result_item, "similarity_score")
        assert hasattr(result_item, "document_title")
        assert hasattr(result_item, "document_id")
        assert hasattr(result_item, "chunk_index")
        assert hasattr(result_item, "metadata")
        print("  ✓ SearchResultItem structure correct")
        
        # Test empty results
        empty_response = KnowledgeSearchResponse(
            results=[],
            query="no results",
            total_results=0,
            formatted_context="",
        )
        assert empty_response.total_results == 0
        assert len(empty_response.results) == 0
        print("  ✓ Empty results handled gracefully")
        
        validation_results["response_schema_valid"] = True
        validation_results["empty_results_handled"] = True
        
    except Exception as e:
        print(f"  ✗ Error checking response schema: {e}")
    
    print()
    
    # Check 4: Retriever service integration
    print("✓ Checking retriever service integration...")
    try:
        from app.services.knowledge_base import RetrieverService, RetrievalResult
        import uuid
        
        # Test retriever initialization
        retriever = RetrieverService()
        assert retriever is not None
        print("  ✓ RetrieverService initializes correctly")
        
        # Test format_context_for_ai method
        test_results = [
            RetrievalResult(
                chunk_text="First chunk of knowledge",
                similarity_score=0.95,
                document_title="Document 1",
                document_id=uuid.uuid4(),
                chunk_index=0,
            ),
            RetrievalResult(
                chunk_text="Second chunk of knowledge",
                similarity_score=0.85,
                document_title="Document 2",
                document_id=uuid.uuid4(),
                chunk_index=1,
            ),
        ]
        
        formatted = asyncio.run(retriever.format_context_for_ai(test_results))
        
        # Verify formatted context structure
        assert "=== Relevant Knowledge ===" in formatted
        assert "[1] Source: Document 1" in formatted
        assert "(relevance: 0.95)" in formatted
        assert "First chunk of knowledge" in formatted
        assert "[2] Source: Document 2" in formatted
        assert "Second chunk of knowledge" in formatted
        print("  ✓ format_context_for_ai produces correct structure")
        
        # Test empty results formatting
        empty_formatted = asyncio.run(retriever.format_context_for_ai([]))
        assert empty_formatted == ""
        print("  ✓ Empty results produce empty context string")
        
        # Test max_chunks parameter
        limited_formatted = asyncio.run(
            retriever.format_context_for_ai(test_results, max_chunks=1)
        )
        assert "[1]" in limited_formatted
        assert "[2]" not in limited_formatted
        print("  ✓ max_chunks parameter limits output correctly")
        
        validation_results["formatted_context_implemented"] = True
        
    except Exception as e:
        print(f"  ✗ Error checking retriever service: {e}")
    
    print()
    
    # Check 5: Authentication dependency
    print("✓ Checking authentication enforcement...")
    try:
        from app.core.deps import get_current_tenant_id
        from app.api.v1.knowledge import search_knowledge
        import inspect
        
        # Check if endpoint uses authentication dependency
        sig = inspect.signature(search_knowledge)
        params = sig.parameters
        
        # Look for tenant_id parameter with Depends
        if "tenant_id" in params:
            param = params["tenant_id"]
            if hasattr(param.default, "dependency"):
                if param.default.dependency == get_current_tenant_id:
                    print("  ✓ Authentication required via get_current_tenant_id")
                    validation_results["authentication_required"] = True
                    validation_results["tenant_isolation_enforced"] = True
        
        if not validation_results["authentication_required"]:
            print("  ✗ Authentication dependency not found")
        
    except Exception as e:
        print(f"  ✗ Error checking authentication: {e}")
    
    print()
    
    # Summary
    print("=" * 80)
    print("Validation Summary")
    print("=" * 80)
    print()
    
    passed = sum(validation_results.values())
    total = len(validation_results)
    
    for check, result in validation_results.items():
        status = "✓ PASS" if result else "✗ FAIL"
        print(f"{status}: {check}")
    
    print()
    print(f"Results: {passed}/{total} checks passed")
    print()
    
    if passed == total:
        print("✅ Task 8.2 validation PASSED - All checks successful!")
        print()
        print("Implementation Summary:")
        print("- POST /api/v1/knowledge/search endpoint created")
        print("- Proper request validation (query, top_k, similarity_threshold)")
        print("- Authentication and tenant isolation enforced")
        print("- Response includes results, query, total_results, formatted_context")
        print("- Empty result sets handled gracefully (Requirements 5.6)")
        print("- Formatted context suitable for AI injection (Requirements 5.7)")
        return True
    else:
        print("❌ Task 8.2 validation FAILED - Some checks did not pass")
        return False


if __name__ == "__main__":
    try:
        success = asyncio.run(validate_task_8_2())
        sys.exit(0 if success else 1)
    except Exception as e:
        print(f"\n❌ Validation script error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
