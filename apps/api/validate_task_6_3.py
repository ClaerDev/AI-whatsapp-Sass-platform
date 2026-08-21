"""Validation script for Task 6.3 implementation"""

import sys
import ast


def validate_python_file(filepath: str) -> tuple[bool, str]:
    """
    Validate Python file syntax.
    
    Args:
        filepath: Path to Python file
        
    Returns:
        Tuple of (is_valid, message)
    """
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            code = f.read()
        
        ast.parse(code)
        return True, f"✓ {filepath}: Valid Python syntax"
    except SyntaxError as e:
        return False, f"✗ {filepath}: Syntax error at line {e.lineno}: {e.msg}"
    except Exception as e:
        return False, f"✗ {filepath}: Error: {e}"


def main():
    """Validate all files created in Task 6.3"""
    
    files_to_validate = [
        "app/schemas/knowledge.py",
        "app/services/knowledge_base/document_service.py",
        "app/services/knowledge_base/background_jobs.py",
        "app/api/v1/knowledge.py",
        "tests/integration/test_knowledge_endpoints.py",
    ]
    
    print("=" * 60)
    print("Task 6.3 Syntax Validation")
    print("=" * 60)
    
    all_valid = True
    
    for filepath in files_to_validate:
        is_valid, message = validate_python_file(filepath)
        print(message)
        
        if not is_valid:
            all_valid = False
    
    print("=" * 60)
    
    if all_valid:
        print("✓ All files have valid Python syntax")
        return 0
    else:
        print("✗ Some files have syntax errors")
        return 1


if __name__ == "__main__":
    sys.exit(main())
