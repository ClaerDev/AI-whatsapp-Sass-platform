"""Validation script for Task 13.3: WhatsApp Webhook Endpoints"""

import ast
import sys
from pathlib import Path


def validate_webhooks_router():
    """Validate webhooks.py router implementation"""
    print("Validating webhooks.py router...")
    
    webhooks_path = Path("app/api/v1/webhooks.py")
    if not webhooks_path.exists():
        print(f"❌ {webhooks_path} not found")
        return False
    
    with open(webhooks_path, "r", encoding="utf-8") as f:
        content = f.read()
    
    # Check for required imports
    required_imports = [
        "from fastapi import APIRouter",
        "from app.services.whatsapp import",
        "WhatsAppWebhookHandler",
    ]
    
    for imp in required_imports:
        if imp not in content:
            print(f"❌ Missing import: {imp}")
            return False
    
    # Check for GET endpoint
    if 'router.get' not in content and '@router.get' not in content:
        print("❌ GET endpoint not found")
        return False
    
    if '"/whatsapp"' not in content:
        print("❌ /whatsapp route not found")
        return False
    
    if "hub_mode" not in content or "hub_verify_token" not in content or "hub_challenge" not in content:
        print("❌ Webhook verification parameters missing")
        return False
    
    # Check for POST endpoint
    if 'router.post' not in content and '@router.post' not in content:
        print("❌ POST endpoint not found")
        return False
    
    # Check for signature verification
    if "X-Hub-Signature-256" not in content:
        print("❌ Signature verification not implemented")
        return False
    
    if "verify_webhook_signature" not in content:
        print("❌ Signature verification call missing")
        return False
    
    # Check for async processing
    if "WhatsAppWebhookHandler" not in content:
        print("❌ WhatsAppWebhookHandler not used")
        return False
    
    if "handle_webhook_event" not in content:
        print("❌ handle_webhook_event not called")
        return False
    
    # Check for proper error handling
    if "TenantMappingError" not in content:
        print("❌ TenantMappingError handling missing")
        return False
    
    print("✅ webhooks.py router validated successfully")
    return True


def validate_router_registration():
    """Validate that webhooks router is registered in __init__.py"""
    print("\nValidating router registration...")
    
    init_path = Path("app/api/v1/__init__.py")
    if not init_path.exists():
        print(f"❌ {init_path} not found")
        return False
    
    with open(init_path, "r", encoding="utf-8") as f:
        content = f.read()
    
    if "from app.api.v1 import" not in content and "webhooks" not in content:
        print("❌ webhooks not imported")
        return False
    
    if "api_router.include_router(webhooks.router)" not in content:
        print("❌ webhooks router not included")
        return False
    
    print("✅ Router registration validated successfully")
    return True


def validate_integration_tests():
    """Validate integration tests exist"""
    print("\nValidating integration tests...")
    
    test_path = Path("tests/integration/test_whatsapp_webhook_endpoint.py")
    if not test_path.exists():
        print(f"❌ {test_path} not found")
        return False
    
    with open(test_path, "r", encoding="utf-8") as f:
        content = f.read()
    
    # Check for test classes
    required_test_classes = [
        "TestWhatsAppWebhookVerification",
        "TestWhatsAppWebhookMessageReception",
        "TestWebhookTenantIsolation",
    ]
    
    for test_class in required_test_classes:
        if test_class not in content:
            print(f"❌ Missing test class: {test_class}")
            return False
    
    # Check for key test methods
    required_tests = [
        "test_successful_webhook_verification",
        "test_successful_message_reception",
        "test_message_reception_without_signature",
        "test_message_reception_with_invalid_signature",
        "test_messages_isolated_by_tenant",
    ]
    
    for test_method in required_tests:
        if test_method not in content:
            print(f"❌ Missing test method: {test_method}")
            return False
    
    print("✅ Integration tests validated successfully")
    return True


def validate_syntax():
    """Validate Python syntax of implementation files"""
    print("\nValidating Python syntax...")
    
    files_to_check = [
        "app/api/v1/webhooks.py",
        "app/api/v1/__init__.py",
        "tests/integration/test_whatsapp_webhook_endpoint.py",
    ]
    
    for file_path in files_to_check:
        path = Path(file_path)
        if not path.exists():
            print(f"❌ {file_path} not found")
            return False
        
        try:
            with open(path, "r", encoding="utf-8") as f:
                ast.parse(f.read())
            print(f"✅ {file_path} syntax valid")
        except SyntaxError as e:
            print(f"❌ Syntax error in {file_path}: {e}")
            return False
    
    return True


def main():
    """Run all validation checks"""
    print("=" * 70)
    print("Task 13.3 Validation: WhatsApp Webhook Endpoints")
    print("=" * 70)
    
    checks = [
        validate_webhooks_router,
        validate_router_registration,
        validate_integration_tests,
        validate_syntax,
    ]
    
    results = []
    for check in checks:
        try:
            results.append(check())
        except Exception as e:
            print(f"❌ Error during validation: {e}")
            results.append(False)
    
    print("\n" + "=" * 70)
    if all(results):
        print("✅ All validation checks passed!")
        print("=" * 70)
        return 0
    else:
        print("❌ Some validation checks failed")
        print("=" * 70)
        return 1


if __name__ == "__main__":
    sys.exit(main())
