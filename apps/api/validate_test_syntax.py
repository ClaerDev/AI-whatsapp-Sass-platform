#!/usr/bin/env python3
"""Validate syntax of test files"""

import ast
import sys
from pathlib import Path


def validate_python_file(filepath):
    """Check if a Python file has valid syntax"""
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            content = f.read()
        ast.parse(content)
        return True, "Syntax valid"
    except SyntaxError as e:
        return False, f"Syntax error: {e}"
    except Exception as e:
        return False, f"Error: {e}"


if __name__ == "__main__":
    test_file = Path(__file__).parent / "tests" / "integration" / "test_multi_tenancy_properties.py"
    
    print(f"Validating: {test_file}")
    print("-" * 60)
    
    valid, message = validate_python_file(test_file)
    
    if valid:
        print(f"✓ {message}")
        print("\nFile structure:")
        with open(test_file, 'r', encoding='utf-8') as f:
            content = f.read()
            tree = ast.parse(content)
            
            functions = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
            test_functions = [f for f in functions if f.startswith('test_')]
            
            print(f"  - Total functions: {len(functions)}")
            print(f"  - Test functions: {len(test_functions)}")
            print(f"\nTest functions found:")
            for test_func in test_functions:
                print(f"  - {test_func}")
        
        sys.exit(0)
    else:
        print(f"✗ {message}")
        sys.exit(1)
