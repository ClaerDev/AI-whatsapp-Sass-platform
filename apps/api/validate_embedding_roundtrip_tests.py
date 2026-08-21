#!/usr/bin/env python3
"""Validate syntax of embedding round-trip property tests"""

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
    test_file = Path(__file__).parent / "tests" / "test_embedding_roundtrip_property.py"
    
    print(f"Validating: {test_file}")
    print("-" * 60)
    
    if not test_file.exists():
        print(f"✗ File not found: {test_file}")
        sys.exit(1)
    
    valid, message = validate_python_file(test_file)
    
    if valid:
        print(f"✓ {message}")
        print("\nFile structure:")
        with open(test_file, 'r', encoding='utf-8') as f:
            content = f.read()
            tree = ast.parse(content)
            
            # Count classes
            classes = [node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
            
            # Count all functions
            functions = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
            
            # Count test functions
            test_functions = [f for f in functions if f.startswith('test_')]
            
            # Count strategy functions
            strategy_functions = [f for f in functions if f.endswith('_strategy')]
            
            print(f"  - Total classes: {len(classes)}")
            print(f"  - Total functions: {len(functions)}")
            print(f"  - Test functions: {len(test_functions)}")
            print(f"  - Strategy functions: {len(strategy_functions)}")
            
            print(f"\nTest classes found:")
            for cls in classes:
                print(f"  - {cls}")
            
            print(f"\nTest functions found:")
            for test_func in test_functions:
                print(f"  - {test_func}")
        
        print("\n" + "=" * 60)
        print("✓ All syntax validation passed!")
        print("=" * 60)
        sys.exit(0)
    else:
        print(f"✗ {message}")
        sys.exit(1)
