"""Validate calendar OAuth test syntax"""

import ast
import sys

def validate_python_file(filepath):
    """Validate Python file syntax"""
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            code = f.read()
        
        ast.parse(code)
        print(f"✓ {filepath} - Syntax is valid")
        return True
    except SyntaxError as e:
        print(f"✗ {filepath} - Syntax error: {e}")
        return False
    except Exception as e:
        print(f"✗ {filepath} - Error: {e}")
        return False

if __name__ == "__main__":
    files_to_validate = [
        "tests/integration/test_calendar_oauth_endpoints.py",
        "app/api/v1/businesses.py",
        "app/api/v1/appointments.py",
        "app/services/appointment_service.py",
        "app/core/config.py",
    ]
    
    all_valid = True
    for filepath in files_to_validate:
        if not validate_python_file(filepath):
            all_valid = False
    
    if all_valid:
        print("\n✓ All files have valid Python syntax")
        sys.exit(0)
    else:
        print("\n✗ Some files have syntax errors")
        sys.exit(1)
