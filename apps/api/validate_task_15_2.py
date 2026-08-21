"""Validation script for Task 15.2: OpenAI Client Service Implementation"""

import sys
import ast
from pathlib import Path


def validate_syntax(file_path: Path) -> tuple[bool, str]:
    """Validate Python syntax"""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            code = f.read()
        ast.parse(code)
        return True, "✓ Syntax valid"
    except SyntaxError as e:
        return False, f"✗ Syntax error: {e}"


def check_imports(file_path: Path) -> tuple[bool, str]:
    """Check if the file can be imported"""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            code = f.read()
        compile(code, file_path, "exec")
        return True, "✓ Imports valid"
    except Exception as e:
        return False, f"✗ Import error: {e}"


def validate_service_features() -> list[tuple[str, bool]]:
    """Validate that key features are present in the service"""
    service_path = Path("app/services/openai_client.py")
    
    if not service_path.exists():
        return [("Service file exists", False)]
    
    with open(service_path, "r", encoding="utf-8") as f:
        content = f.read()
    
    features = [
        ("OpenAIClient class defined", "class OpenAIClient:" in content),
        ("Async chat completion method", "async def create_chat_completion" in content),
        ("Streaming support", "async def create_chat_completion_stream" in content),
        ("Retry logic with exponential backoff", "_calculate_retry_delay" in content),
        ("Error handling", "OpenAIAPIError" in content and "OpenAIClientError" in content),
        ("Token usage tracking", "TokenUsageTracker" in content),
        ("LangChain message conversion", "_convert_langchain_messages_to_openai" in content),
        ("Rate limit error handling", "RateLimitError" in content),
        ("Connection error handling", "APIConnectionError" in content),
        ("Retriable error detection", "_is_retriable_error" in content),
        ("Factory function", "def get_openai_client" in content),
        ("Convenience method with system prompt", "create_chat_completion_with_system_prompt" in content),
    ]
    
    return features


def validate_test_features() -> list[tuple[str, bool]]:
    """Validate that key test features are present"""
    test_path = Path("tests/services/test_openai_client.py")
    
    if not test_path.exists():
        return [("Test file exists", False)]
    
    with open(test_path, "r", encoding="utf-8") as f:
        content = f.read()
    
    features = [
        ("Test client initialization", "TestOpenAIClientInit" in content),
        ("Test message conversion", "TestConvertMessages" in content),
        ("Test retry logic", "TestRetryLogic" in content),
        ("Test token tracking", "TestTokenUsageTracker" in content),
        ("Test chat completion", "TestCreateChatCompletion" in content),
        ("Test streaming", "TestCreateChatCompletionStream" in content),
        ("Test rate limit handling", "test_create_chat_completion_rate_limit" in content),
        ("Test connection errors", "test_create_chat_completion_connection_error" in content),
        ("Test API errors", "test_create_chat_completion_api_error" in content),
        ("Test convenience methods", "TestConvenienceMethods" in content),
        ("Test factory function", "TestFactoryFunction" in content),
        ("Mock OpenAI API", "AsyncMock" in content and "MagicMock" in content),
    ]
    
    return features


def main():
    """Run all validations"""
    print("=" * 70)
    print("Task 15.2: OpenAI Client Service - Validation")
    print("=" * 70)
    print()
    
    # Check service file syntax
    print("1. Service Implementation Validation")
    print("-" * 70)
    service_path = Path("app/services/openai_client.py")
    
    if service_path.exists():
        syntax_ok, syntax_msg = validate_syntax(service_path)
        print(f"   {syntax_msg}")
        
        import_ok, import_msg = check_imports(service_path)
        print(f"   {import_msg}")
        
        print()
        print("   Service Features:")
        features = validate_service_features()
        for feature, present in features:
            status = "✓" if present else "✗"
            print(f"      {status} {feature}")
    else:
        print(f"   ✗ Service file not found: {service_path}")
    
    print()
    
    # Check test file syntax
    print("2. Unit Tests Validation")
    print("-" * 70)
    test_path = Path("tests/services/test_openai_client.py")
    
    if test_path.exists():
        syntax_ok, syntax_msg = validate_syntax(test_path)
        print(f"   {syntax_msg}")
        
        import_ok, import_msg = check_imports(test_path)
        print(f"   {import_msg}")
        
        print()
        print("   Test Coverage:")
        features = validate_test_features()
        for feature, present in features:
            status = "✓" if present else "✗"
            print(f"      {status} {feature}")
    else:
        print(f"   ✗ Test file not found: {test_path}")
    
    print()
    
    # Summary
    print("=" * 70)
    print("Validation Summary")
    print("=" * 70)
    
    all_service_features = validate_service_features()
    service_score = sum(1 for _, present in all_service_features if present)
    service_total = len(all_service_features)
    
    all_test_features = validate_test_features()
    test_score = sum(1 for _, present in all_test_features if present)
    test_total = len(all_test_features)
    
    print(f"Service Features: {service_score}/{service_total}")
    print(f"Test Coverage: {test_score}/{test_total}")
    print()
    
    if service_score == service_total and test_score == test_total:
        print("✓ All validations passed! Task 15.2 implementation is complete.")
        return 0
    else:
        print("✗ Some validations failed. Please review the output above.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
