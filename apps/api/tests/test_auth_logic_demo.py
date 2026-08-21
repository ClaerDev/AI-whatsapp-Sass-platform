"""
Demonstration script for authentication logic (no database required).

This script demonstrates that the authentication logic works correctly
by testing the core security functions without requiring database setup.

Run with: python tests/test_auth_logic_demo.py
"""

import sys
import uuid
from pathlib import Path

# Add app to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.security import (
    get_password_hash,
    verify_password,
    create_access_token,
    create_refresh_token,
    decode_access_token,
    verify_refresh_token,
)
from app.schemas.auth import UserCreate, UserLogin


def test_password_hashing():
    """Test password hashing and verification"""
    print("=" * 60)
    print("Testing Password Hashing")
    print("=" * 60)
    
    password = "SecurePassword123"
    print(f"\nOriginal password: {password}")
    
    # Hash the password
    hashed = get_password_hash(password)
    print(f"Hashed password: {hashed[:50]}...")
    
    # Verify correct password
    is_valid = verify_password(password, hashed)
    print(f"\nVerify correct password: {is_valid}")
    assert is_valid, "Password verification should succeed"
    
    # Verify incorrect password
    is_invalid = verify_password("WrongPassword", hashed)
    print(f"Verify wrong password: {is_invalid}")
    assert not is_invalid, "Wrong password should fail verification"
    
    print("✅ Password hashing works correctly\n")


def test_jwt_tokens():
    """Test JWT token creation and verification"""
    print("=" * 60)
    print("Testing JWT Token Creation and Verification")
    print("=" * 60)
    
    # Create sample user data
    user_id = str(uuid.uuid4())
    tenant_id = str(uuid.uuid4())
    email = "owner@business.com"
    role = "business_owner"
    
    print(f"\nUser ID: {user_id}")
    print(f"Tenant ID: {tenant_id}")
    print(f"Email: {email}")
    print(f"Role: {role}")
    
    # Create access token
    access_token = create_access_token(
        user_id=user_id,
        tenant_id=tenant_id,
        email=email,
        role=role,
    )
    print(f"\nAccess Token: {access_token[:50]}...")
    
    # Decode access token
    payload = decode_access_token(access_token)
    print(f"\nDecoded payload:")
    print(f"  - sub (user_id): {payload['sub']}")
    print(f"  - tenant_id: {payload['tenant_id']}")
    print(f"  - email: {payload['email']}")
    print(f"  - role: {payload['role']}")
    print(f"  - exp (expiration): {payload['exp']}")
    print(f"  - iat (issued at): {payload['iat']}")
    
    # Verify payload matches
    assert payload['sub'] == user_id
    assert payload['tenant_id'] == tenant_id
    assert payload['email'] == email
    assert payload['role'] == role
    
    print("\n✅ Access token works correctly")
    
    # Create refresh token
    refresh_token = create_refresh_token(user_id=user_id, tenant_id=tenant_id)
    print(f"\nRefresh Token: {refresh_token[:50]}...")
    
    # Verify refresh token
    refresh_payload = verify_refresh_token(refresh_token)
    print(f"\nRefresh payload:")
    print(f"  - sub (user_id): {refresh_payload['sub']}")
    print(f"  - tenant_id: {refresh_payload['tenant_id']}")
    print(f"  - type: {refresh_payload['type']}")
    
    assert refresh_payload['sub'] == user_id
    assert refresh_payload['tenant_id'] == tenant_id
    assert refresh_payload['type'] == 'refresh'
    
    print("\n✅ Refresh token works correctly\n")


def test_tenant_isolation():
    """Test that different tenants get different token data"""
    print("=" * 60)
    print("Testing Multi-Tenancy Isolation")
    print("=" * 60)
    
    user_id = str(uuid.uuid4())
    tenant_1 = str(uuid.uuid4())
    tenant_2 = str(uuid.uuid4())
    
    print(f"\nUser ID: {user_id}")
    print(f"Tenant 1: {tenant_1}")
    print(f"Tenant 2: {tenant_2}")
    
    # Create tokens for each tenant
    token_1 = create_access_token(
        user_id=user_id,
        tenant_id=tenant_1,
        email="user@tenant1.com",
        role="business_owner",
    )
    
    token_2 = create_access_token(
        user_id=user_id,
        tenant_id=tenant_2,
        email="user@tenant2.com",
        role="business_owner",
    )
    
    # Decode both tokens
    payload_1 = decode_access_token(token_1)
    payload_2 = decode_access_token(token_2)
    
    print(f"\nToken 1 tenant_id: {payload_1['tenant_id']}")
    print(f"Token 2 tenant_id: {payload_2['tenant_id']}")
    
    # Verify tenant isolation
    assert payload_1['tenant_id'] != payload_2['tenant_id']
    assert payload_1['tenant_id'] == tenant_1
    assert payload_2['tenant_id'] == tenant_2
    
    print("\n✅ Tenant isolation works correctly\n")


def test_schema_validation():
    """Test Pydantic schema validation"""
    print("=" * 60)
    print("Testing Schema Validation")
    print("=" * 60)
    
    # Test valid user creation
    print("\n1. Valid user creation data:")
    valid_data = {
        "business_name": "Test Business",
        "email": "owner@test.com",
        "password": "SecurePass123",
        "full_name": "John Doe",
    }
    
    try:
        user = UserCreate(**valid_data)
        print(f"   ✅ Created UserCreate: {user.email}, {user.business_name}")
    except Exception as e:
        print(f"   ❌ Failed: {e}")
        raise
    
    # Test weak password
    print("\n2. Weak password (too short):")
    try:
        weak_data = valid_data.copy()
        weak_data["password"] = "Weak1"
        user = UserCreate(**weak_data)
        print(f"   ❌ Should have rejected weak password")
        raise AssertionError("Weak password was accepted")
    except ValueError as e:
        print(f"   ✅ Correctly rejected: {e}")
    
    # Test password without uppercase
    print("\n3. Password without uppercase:")
    try:
        no_upper = valid_data.copy()
        no_upper["password"] = "nouppercase123"
        user = UserCreate(**no_upper)
        print(f"   ❌ Should have rejected password without uppercase")
        raise AssertionError("Password without uppercase was accepted")
    except ValueError as e:
        print(f"   ✅ Correctly rejected: {e}")
    
    # Test invalid email
    print("\n4. Invalid email format:")
    try:
        invalid_email = valid_data.copy()
        invalid_email["email"] = "not-an-email"
        user = UserCreate(**invalid_email)
        print(f"   ❌ Should have rejected invalid email")
        raise AssertionError("Invalid email was accepted")
    except ValueError as e:
        print(f"   ✅ Correctly rejected: {e}")
    
    # Test valid login
    print("\n5. Valid login data:")
    try:
        login = UserLogin(email="user@test.com", password="AnyPassword123")
        print(f"   ✅ Created UserLogin: {login.email}")
    except Exception as e:
        print(f"   ❌ Failed: {e}")
        raise
    
    print("\n✅ All schema validations work correctly\n")


def test_invalid_token():
    """Test that invalid tokens are rejected"""
    print("=" * 60)
    print("Testing Invalid Token Handling")
    print("=" * 60)
    
    invalid_token = "invalid.jwt.token"
    print(f"\nAttempting to decode invalid token: {invalid_token}")
    
    payload = decode_access_token(invalid_token)
    print(f"Result: {payload}")
    
    assert payload is None, "Invalid token should return None"
    print("✅ Invalid tokens are correctly rejected\n")


def test_refresh_vs_access_token():
    """Test that access tokens cannot be used as refresh tokens"""
    print("=" * 60)
    print("Testing Token Type Verification")
    print("=" * 60)
    
    user_id = str(uuid.uuid4())
    tenant_id = str(uuid.uuid4())
    
    # Create access token
    access_token = create_access_token(
        user_id=user_id,
        tenant_id=tenant_id,
        email="test@test.com",
        role="business_owner",
    )
    
    print("\nCreated access token")
    print("Attempting to verify as refresh token...")
    
    # Try to verify access token as refresh token
    result = verify_refresh_token(access_token)
    print(f"Result: {result}")
    
    assert result is None, "Access token should not verify as refresh token"
    print("✅ Token type verification works correctly\n")


def main():
    """Run all demonstration tests"""
    print("\n" + "=" * 60)
    print("AUTHENTICATION LOGIC DEMONSTRATION")
    print("Testing without database connection")
    print("=" * 60 + "\n")
    
    try:
        test_password_hashing()
        test_jwt_tokens()
        test_tenant_isolation()
        test_schema_validation()
        test_invalid_token()
        test_refresh_vs_access_token()
        
        print("=" * 60)
        print("ALL TESTS PASSED ✅")
        print("=" * 60)
        print("\nAuthentication system is working correctly!")
        print("Ready for integration with database and API endpoints.")
        print("\n")
        
    except Exception as e:
        print("\n" + "=" * 60)
        print("TEST FAILED ❌")
        print("=" * 60)
        print(f"\nError: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
